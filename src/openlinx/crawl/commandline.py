"""Render a Crawl Command from resolved, redacted settings in a stable flag order."""

import re
import shlex
from collections.abc import Iterator, Mapping
from pathlib import PurePath
from typing import Any

import msgspec

from openlinx.crawl.settings import CrawlSettings
from openlinx.naming import COMMAND_NAME
from openlinx.output.crawl_hints import powershell_literal

_ORDER = (
    "scope",
    "include",
    "exclude",
    "strip_params",
    "max_depth",
    "max_urls",
    "ignore_robots",
    "robots_user_agent",
    "follow_nofollow",
    "check_external",
    "concurrency",
    "rate",
    "user_agent",
    "header",
    "auth",
    "proxy",
    "timeout",
    "retries",
    "max_redirects",
    "network_wait",
)


class RenderedCommand(msgspec.Struct, frozen=True):
    argv: tuple[str, ...]
    sh: str
    powershell: str


def _powershell(argument: str) -> str:
    if re.fullmatch(r"[a-zA-Z0-9+=:./_-]+", argument):
        return argument
    return powershell_literal(argument)


def _flags(
    crawl: Mapping[str, Any], explicit_settings: frozenset[str], *, links: bool
) -> Iterator[str]:
    for key in _ORDER:
        default = CrawlSettings.model_fields[key].default
        if key == "max_depth" and not links:
            default = 0
        if key not in crawl or (crawl[key] == default and key not in explicit_settings):
            continue
        name = key.replace("_", "-")
        value = crawl[key]
        if value is None and key in ("auth", "proxy"):
            # Keep the override in one token even in shells that drop empty arguments.
            yield "--" + name + "="
        elif isinstance(value, bool):
            yield ("--" if value else "--no-") + name
        else:
            for item in value if isinstance(value, list) else (value,):
                yield "--" + name
                yield str(item)


def render_command(
    source: str | PurePath | tuple[str, ...],
    crawl: Mapping[str, Any],
    *,
    explicit_settings: frozenset[str] = frozenset(),
    detach: bool = False,
) -> RenderedCommand:
    inputs: tuple[str, ...]
    if isinstance(source, str):
        inputs = (source,)
    elif isinstance(source, PurePath):
        inputs = ("--list", str(source))
    else:
        inputs = tuple(token for url in source for token in ("--sitemap", url))
    flags = _flags(crawl, explicit_settings, links=isinstance(source, str))
    argv = (COMMAND_NAME, "crawl", *inputs, *flags)
    if detach:
        argv += ("--detach",)
    return RenderedCommand(argv, shlex.join(argv), " ".join(map(_powershell, argv)))
