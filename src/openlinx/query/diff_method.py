"""Compare recorded Crawl settings without applying current defaults or exposing values."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypeGuard

from pydantic import ValidationError
from yarl import URL

from openlinx.crawl.setting_rules import as_headers, as_robots_token, as_user_agent
from openlinx.extract.settings import ContentAreaSettings
from openlinx.naming import CRAWLER_PAGE_URL, PRODUCT_NAME
from openlinx.store.crawls import recorded_scope

type Strings = tuple[str, ...]
type Filters = tuple[Strings, Strings]
type Scope = tuple[str, Strings, str | None, Filters]


@dataclass(frozen=True, kw_only=True)
class Method:
    crawl_mode: str | None
    scope: Scope | None
    strip_params: Strings | None
    ignore_robots: bool | None
    robots_user_agent: str | None
    user_agent: str | None
    hosts: Strings | None
    languages: Strings | None
    content_area: Filters | None


def _unique(items: list[tuple[str, object]]) -> dict[str, object]:
    # Preserve the uncertainty at the repeated key, without losing unrelated evidence.
    fields: dict[str, object] = {}
    for key, value in items:
        fields[key] = value if key not in fields else _AMBIGUOUS
    return fields


_AMBIGUOUS = object()


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _decode(value: object) -> Mapping[str, object]:
    if not isinstance(value, str):
        return {}
    try:
        # No method field takes an integer. A wide Rule threshold must not invalidate
        # the entire configuration when this Python has a lower decimal digit limit.
        return _mapping(
            json.loads(value, object_pairs_hook=_unique, parse_int=lambda _: _AMBIGUOUS)
        )
    except (ValueError, RecursionError):
        return {}


def _strings(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _content_area(data: Mapping[str, object]) -> Filters | None:
    # Pass both fields explicitly. Missing evidence cannot inherit today's defaults.
    inputs = {key: data.get(key) for key in ("include", "exclude")}
    try:
        area = ContentAreaSettings.model_validate(inputs, strict=True).content_area()
    except ValidationError:
        return None
    return area.include, area.exclude


def _scope(data: Mapping[str, object]) -> Scope | None:
    try:
        scope = recorded_scope(data)
    except ValueError:
        return None
    filters = tuple(scope["include"]), tuple(scope["exclude"])
    return scope["mode"], tuple(scope["hosts"]), scope["folder"], filters


def _robots(value: object) -> str | None:
    if isinstance(value, str):
        try:
            return as_robots_token(value)
        except ValueError:
            return None
    return None


def _headers(value: object) -> tuple[tuple[str, str], ...] | None:
    if _strings(value):
        try:
            return as_headers(value)
        except ValueError:
            return None
    return None


def _user_agent(
    policy: Mapping[str, object],
    headers: tuple[tuple[str, str], ...] | None,
    dedicated: object,
    version: object,
) -> str | None:
    custom = policy.get("custom_user_agent")
    if custom is True:
        if headers is None:
            return None
        return next((v for k, v in headers if k.lower() == "user-agent"), None)
    if custom is not False:
        return None
    if isinstance(dedicated, str):
        try:
            return as_user_agent(dedicated).strip(" \t")
        except ValueError:
            return None
    if dedicated is None and version == "0.1.0rc1":
        return f"{PRODUCT_NAME}/{version} (+{CRAWLER_PAGE_URL})"
    return None


def method(metadata: Mapping[str, object], *, single_run: bool) -> Method:
    mode = metadata.get("crawl_mode")
    config = _decode(metadata.get("config"))
    crawl = _mapping(config.get("crawl"))
    strip = crawl.get("strip_params")
    ignore = crawl.get("ignore_robots")
    headers = _headers(crawl.get("header"))
    return Method(
        crawl_mode=mode if isinstance(mode, str) and mode in ("links", "sitemap", "list") else None,
        scope=_scope(_decode(metadata.get("scope"))),
        strip_params=tuple(strip) if _strings(strip) else None,
        ignore_robots=ignore if isinstance(ignore, bool) else None,
        robots_user_agent=_robots(crawl.get("robots_user_agent")),
        user_agent=_user_agent(
            _mapping(config.get("request_policy")),
            headers,
            crawl.get("user_agent", _AMBIGUOUS),
            # Only the creating version is recorded. Later runs may use a different default.
            metadata.get("tool_version") if single_run else None,
        ),
        hosts=None if headers is None else tuple(v for k, v in headers if k.lower() == "host"),
        languages=None
        if headers is None
        else tuple(v for k, v in headers if k.lower() == "accept-language"),
        content_area=_content_area(_mapping(config.get("content_area"))),
    )


def _hosts(url: str, hosts: Strings | None) -> Strings | None:
    if hosts is None or len(set(hosts)) > 1:
        return None
    if hosts:
        return hosts
    # Match the Fetcher's encoded request URL, including IPv6 brackets and non-default ports.
    try:
        generated = URL(url, encoded=True).host_port_subcomponent
    except ValueError:
        return None
    return (generated,) if generated else None


def differences(url: str, a: Method, b: Method) -> tuple[str | None, str | None]:
    """Return the first difference for Page fields and for Content Area measurements."""
    first = None
    for name, left, right in (
        ("crawl_mode", a.crawl_mode, b.crawl_mode),
        ("scope", a.scope, b.scope),
        ("strip_params", a.strip_params, b.strip_params),
        ("ignore_robots", a.ignore_robots, b.ignore_robots),
        ("robots_user_agent", a.robots_user_agent, b.robots_user_agent),
        ("user_agent", a.user_agent, b.user_agent),
        ("request_headers", _hosts(url, a.hosts), _hosts(url, b.hosts)),
        ("request_headers", a.languages, b.languages),
    ):
        if left is None or right is None:
            return "missing_method", "missing_method"
        if first is None and left != right:
            first = name
    if a.content_area is None or b.content_area is None:
        return first, "missing_method"
    if a.content_area != b.content_area:
        return first, first or "content_area"
    return first, first
