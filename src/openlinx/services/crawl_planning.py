"""Resolve the Seed, Scope, request policy and recorded settings for a new or continued Crawl."""

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from openlinx.crawl.fetch.fetcher import (
    DEFAULT_USER_AGENT,
    FetchPolicy,
)
from openlinx.crawl.fetch.proxy import SECRET_KEYS, ProxyVariables
from openlinx.crawl.list_input import ListedSeeds
from openlinx.crawl.scope import MAX_URL_LENGTH, ScopeDecision, ScopeRules, input_scope, scope_rules
from openlinx.crawl.setting_rules import as_headers
from openlinx.crawl.settings import CrawlSettings
from openlinx.crawl.urls import (
    InvalidUrl,
    InvalidUrlReason,
    NormalizedUrl,
    Seed,
    normalize_url,
    parse_seed,
    strip_params_pattern,
    url_origin,
    url_path,
)
from openlinx.output.codes import (
    CRAWL_FILE_INVALID,
    EMPTY_LIST,
    INVALID_PATTERN,
    INVALID_URL,
    INVALID_VALUE,
    OPTION_CONFLICT,
    SECRETS_REQUIRED,
    SEED_OUT_OF_SCOPE,
    SUBFOLDER_IS_ROOT,
)
from openlinx.output.diagnostics import Diagnostic, OpenLinxError
from openlinx.rules.settings import RulesSettings
from openlinx.services.crawl_secrets import (
    check_fresh_proxy,
    check_recorded_proxy,
    restored_headers,
)
from openlinx.services.rules import rule_rows
from openlinx.services.settings import default_tables
from openlinx.store.records import (
    CrawlMode,
    NewCrawl,
    RecordedCrawl,
    SecretNames,
)
from openlinx.store.redaction import SecretValues, redact, secret_values
from openlinx.store.settings import StoreSettings
from openlinx.store.transitions import check_transition
from openlinx.workspace.discovery import (
    requested_workspace,
    resolve_workspace,
    workspace_for_seed,
)
from openlinx.workspace.names import supplied_name
from openlinx.workspace.settings import Settings, load_settings, refused_given_value
from openlinx.workspace.tables import SecretPolicy, SettingsTables

_SEED_PROBLEMS: Mapping[InvalidUrlReason, str] = {
    "malformed": "is not a valid URL",
    "unsupported_scheme": "is not an http or https URL",
    "missing_host": "has no host",
    "invalid_host": "has a host that is not valid",
}


@dataclass(frozen=True)
class SitemapFiles:
    urls: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class CrawlRequest:
    seed: str | ListedSeeds | SitemapFiles
    cwd: Path
    home: Path
    workspace: Path | None
    command_argv: Sequence[str]
    # Settings given as flags, by table: they override the settings file.
    flags: Mapping[str, Mapping[str, Any]]
    # The command line's tokens that take a secret, such as --token, which the file redacts:
    # no default, so a caller that forgot them never records a secret in the clear.
    secret_flags: Mapping[str, SecretPolicy]
    option_arities: Mapping[str, int] = field(default_factory=dict)
    # --subdomains: the same as the scope "subdomains", which conflicts with another one.
    subdomains: bool = False
    crawl_name: str | None = None
    workspace_name: str | None = None


@dataclass(frozen=True, kw_only=True)
class CrawlPlan:
    seeds: tuple[NormalizedUrl, ...]
    urls_listed: int
    input_warnings: tuple[Diagnostic, ...]
    explicit_settings: frozenset[str]
    settings: CrawlSettings
    scope: ScopeRules
    strip_params: re.Pattern[str] | None
    fetch_policy: FetchPolicy
    new_crawl: NewCrawl
    workspace_explicit: bool
    # Every table as loaded, from which default_hooks takes the built-in hook configs.
    loaded: Settings


class _Override(Enum):
    KEEP = "keep"


# An override left out: the continue runs with the recorded value.
KEEP = _Override.KEEP


@dataclass(frozen=True, slots=True, kw_only=True)
class CrawlOverrides:
    """Continue settings and fresh credentials that recording cannot retain.

    KEEP preserves recorded values. Enabled auth and masked proxy credentials need fresh
    input. None or empty auth disables it, and None or empty proxy selects current
    environment handling. Header entries restore only recorded sensitive name/occurrence slots;
    they cannot override harmless headers. The resume Command rejects a lower URL limit
    before admitting another run. The limit covers the whole Crawl.
    """

    max_urls: int | Literal[_Override.KEEP] | None = KEEP
    concurrency: int | Literal[_Override.KEEP] = KEEP
    rate: float | Literal[_Override.KEEP] | None = KEEP
    auth: str | Literal[_Override.KEEP] | None = KEEP
    header: tuple[str, ...] | Literal[_Override.KEEP] = KEEP
    proxy: str | Literal[_Override.KEEP] | None = KEEP

    def given(self) -> dict[str, Any]:
        values = {field.name: getattr(self, field.name) for field in fields(self)}
        return {name: value for name, value in values.items() if value is not KEEP}


@dataclass(frozen=True, slots=True, kw_only=True)
class RunPlan:
    """What a run crawls with: a start's plan, or what a continue read from the file."""

    seeds: tuple[NormalizedUrl, ...]
    settings: CrawlSettings
    scope: ScopeRules
    strip_params: re.Pattern[str] | None
    crawl_mode: CrawlMode
    fetch_policy: FetchPolicy
    secrets: SecretValues


def plan_crawl(request: CrawlRequest, tables: SettingsTables | None = None) -> CrawlPlan:
    """Validation and config resolution, before anything is created; `tables`
    are the built-in ones unless given."""
    # The first input selects the Workspace before we know its strip_params setting.
    source = request.seed
    mode: CrawlMode
    if isinstance(source, ListedSeeds):
        mode = "list"
        if not source.seeds:
            raise OpenLinxError(EMPTY_LIST, "The list contains no valid HTTP or HTTPS URLs.")
        initial_url = source.seeds[0].url
    elif isinstance(source, SitemapFiles):
        mode = "sitemap"
        if not source.urls:
            raise TypeError("Sitemap mode requires an input URL.")
        initial_url = _sitemap_url(source.urls[0], None)
    else:
        mode = "links"
        initial_url = _seed(source, None)
    if request.crawl_name is not None:
        supplied_name(request.crawl_name, "--crawl-name")
    flags = _with_subdomains(request.flags) if request.subdomains else request.flags
    workspace = (
        requested_workspace(request.home, request.workspace, request.workspace_name)
        if request.workspace_name is not None
        else resolve_workspace(cwd=request.cwd, flag=request.workspace, home=request.home)
    )
    workspace = workspace_for_seed(workspace, initial_url)
    if tables is None:
        tables = default_tables()
    settings = load_settings(workspace, tables, flags)
    crawl_settings = settings.table(CrawlSettings)
    if mode != "links":
        _check_input_policy(mode, crawl_settings.auth, crawl_settings.header)
        if crawl_settings.scope == "subfolder":
            raise OpenLinxError(OPTION_CONFLICT, "A subfolder Scope needs Follow links mode.")
        if "max_depth" not in crawl_settings.model_fields_set:
            crawl_settings = crawl_settings.model_copy(update={"max_depth": 0})
            settings = replace(
                settings, root=settings.root.model_copy(update={"crawl": crawl_settings})
            )
    parsed_headers = as_headers(crawl_settings.header)
    supplied = flags.get("crawl", {})
    custom_user_agent = any(name.lower() == "user-agent" for name, _ in parsed_headers) and (
        crawl_settings.user_agent is None
        or ("header" in supplied and supplied.get("user_agent") is None)
    )
    strip_params = strip_params_pattern(crawl_settings.strip_params)
    warnings: tuple[Diagnostic, ...] = ()
    files: tuple[NormalizedUrl, ...] = ()
    if isinstance(source, ListedSeeds):
        seeds = source.distinct(strip_params)
        warnings = source.warnings
    elif isinstance(source, SitemapFiles):
        files = tuple(dict.fromkeys(_sitemap_url(text, strip_params) for text in source.urls))
        seeds = ()
    else:
        seeds = (Seed(source, _seed(source, strip_params)),)
    include = _patterns(crawl_settings.include, "include")
    exclude = _patterns(crawl_settings.exclude, "exclude")
    urls = tuple(seed.url for seed in seeds)
    if mode == "links":
        scope = scope_rules(urls[0], scope=crawl_settings.scope, include=include, exclude=exclude)
    else:
        scope = input_scope(
            files or urls, scope=crawl_settings.scope, include=include, exclude=exclude
        )
    if scope.folder == "/":
        raise _subfolder_is_root(seeds[0].url)
    for seed in seeds:
        decision = scope.decide(seed.url)
        if not decision.in_scope:
            raise _seed_out_of_scope(seed.url, decision)
    proxies = ProxyVariables.of(os.environ)
    new_crawl = NewCrawl(
        workspace=workspace,
        crawl_mode=mode,
        seeds=[seed.given for seed in seeds],
        sitemap_inputs=files,
        crawl_name=request.crawl_name,
        command_argv=request.command_argv,
        cwd=request.cwd,
        # Every registered table, resolved.
        config={
            **settings.root.model_dump(mode="json"),
            **_environment(proxies),
            "request_policy": {"custom_user_agent": custom_user_agent},
        },
        scope=scope.to_json(),
        secret_names=SecretNames(
            flags=request.secret_flags,
            settings={**tables.secret_settings(), **_PROXY_SECRETS},
            option_arities=request.option_arities,
        ),
        journal_setting=settings.table(StoreSettings).journal_mode,
        rules=rule_rows(settings.table(RulesSettings).model_dump()),
        settings_file=settings.source_file,
        section_crawl=scope.section_crawl,
    )
    return CrawlPlan(
        seeds=urls,
        urls_listed=source.urls_listed if isinstance(source, ListedSeeds) else 0,
        input_warnings=warnings,
        explicit_settings=frozenset(supplied),
        settings=crawl_settings,
        scope=scope,
        strip_params=strip_params,
        fetch_policy=_fetch_policy(crawl_settings, proxies, custom_user_agent=custom_user_agent),
        new_crawl=new_crawl,
        workspace_explicit=request.workspace is not None or request.workspace_name is not None,
        loaded=settings,
    )


# A proxy URL may hold a password; redaction keeps its user and host for diagnostics.
_PROXY_SECRETS: Mapping[str, SecretPolicy] = {f"environment.{key}": True for key in SECRET_KEYS}


def _check_input_policy(mode: CrawlMode, auth: str | None, headers: Sequence[str]) -> None:
    # A document can add Internal hosts, including the hosts of robots.txt requests.
    if mode != "links" and (auth or headers):
        raise OpenLinxError(
            OPTION_CONFLICT,
            "List and Sitemap modes cannot use Basic Auth or custom request headers.",
            hint="Remove --auth and --header and their Workspace settings. "
            "Use --user-agent for the crawler's identity.",
        )


def _fetch_policy(
    settings: CrawlSettings, proxies: ProxyVariables, *, custom_user_agent: bool
) -> FetchPolicy:
    headers = as_headers(settings.header)
    if settings.auth and any(name.lower() == "authorization" for name, _ in headers):
        raise OpenLinxError(
            INVALID_VALUE,
            "Basic Auth conflicts with a custom Authorization header.",
            hint="Use either crawl.auth or an Authorization entry in crawl.header.",
        )
    return FetchPolicy(
        user_agent=settings.user_agent or DEFAULT_USER_AGENT,
        proxies=proxies,
        timeout_seconds=settings.timeout,
        headers=headers,
        custom_user_agent=custom_user_agent,
        auth=settings.auth,
        proxy=settings.proxy,
    )


def _environment(proxies: ProxyVariables) -> dict[str, dict[str, str]]:
    used = proxies.recorded()
    return {"environment": used} if used else {}


def _sitemap_url(text: str, strip_params: re.Pattern[str] | None) -> NormalizedUrl:
    url = normalize_url(text, strip_params)
    if isinstance(url, InvalidUrl):
        raise OpenLinxError(
            INVALID_URL,
            "Invalid sitemap URL.",
            hint="Give --sitemap an absolute HTTP or HTTPS URL without credentials.",
            details={"reason": url.reason},
        )
    return url


def _seed(
    text: str, strip_params: re.Pattern[str] | None, *, mode: CrawlMode = "links"
) -> NormalizedUrl:
    seed = parse_seed(text, strip_params) if mode == "links" else normalize_url(text, strip_params)
    if isinstance(seed, InvalidUrl):
        raise _invalid_seed(text, seed.reason)
    return seed


def _patterns(texts: Sequence[str], key: str) -> tuple[re.Pattern[str], ...]:
    patterns = []
    for text in texts:
        try:
            patterns.append(re.compile(text))
        except (re.error, OverflowError, RecursionError) as error:
            raise OpenLinxError(
                INVALID_PATTERN,
                f"The pattern {text} is not a valid regular expression: {error}.",
                hint=f"Fix it in --{key} or in {key} of the settings file's [crawl] table: "
                "a Python regular expression, with a literal character such as ( or ? escaped.",
                details={"pattern": text},
            ) from None
    return tuple(patterns)


def new_run_plan(plan: CrawlPlan) -> RunPlan:
    """Collect the settings and redaction values used throughout a first run."""
    return RunPlan(
        seeds=plan.seeds,
        settings=plan.settings,
        scope=plan.scope,
        strip_params=plan.strip_params,
        crawl_mode=plan.new_crawl.crawl_mode,
        fetch_policy=plan.fetch_policy,
        secrets=secret_values(plan.new_crawl.config, plan.new_crawl.secret_names.settings),
    )


def continued_run_plan(
    recorded: RecordedCrawl, overrides: CrawlOverrides, path: Path
) -> tuple[RunPlan, dict[str, Any]]:
    """Resolve the continued run and its redacted settings before admission writes either."""
    # Admission checks the transition again while holding the Writer's connection.
    check_transition(recorded.state, "running", None)
    custom_user_agent = _recorded_user_agent(recorded.config, path)
    given = overrides.given()
    saved = recorded.config["crawl"]
    for inputs in (saved, given):
        _check_input_policy(recorded.crawl_mode, inputs.get("auth"), inputs.get("header", ()))
    if "proxy" not in given:
        check_recorded_proxy(saved.get("proxy"), path)
    if saved.get("auth") is not None and "auth" not in given:
        raise OpenLinxError(
            SECRETS_REQUIRED,
            "Continuing this Crawl requires fresh Basic Auth credentials.",
            hint="Supply fresh credentials through --auth or crawl.auth.",
            details={"key": "crawl.auth"},
        )
    headers = restored_headers(saved.get("header", []), given.pop("header", ()))
    try:
        settings = CrawlSettings.model_validate({**saved, **given, "header": headers})
    # Only an override can be refused: the recorded values passed when the Crawl started.
    except ValidationError as error:
        refused = refused_given_value(error, {"crawl": given}, table="crawl")
        if refused is None:
            raise
        raise refused from error
    if "proxy" in given:
        check_fresh_proxy(settings.proxy)
    strip_params = strip_params_pattern(settings.strip_params)
    # The proxy variables of the continue's own environment, as a start reads them, recorded in
    # place of the start's.
    proxies = ProxyVariables.of(os.environ)
    environment = _environment(proxies)
    runtime = {"crawl": settings.model_dump(mode="json"), **environment}
    secret_names = SecretNames(settings={**default_tables().secret_settings(), **_PROXY_SECRETS})
    try:
        seeds = tuple(
            _seed(text, strip_params, mode=recorded.crawl_mode) for text in recorded.seeds
        )
    except OpenLinxError as error:
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} has an invalid recorded Seed.",
            details={"file": str(path)},
        ) from error
    planned = RunPlan(
        seeds=seeds,
        settings=settings,
        scope=ScopeRules.from_json(recorded.scope),
        strip_params=strip_params,
        crawl_mode=recorded.crawl_mode,
        fetch_policy=_fetch_policy(settings, proxies, custom_user_agent=custom_user_agent),
        secrets=secret_values(runtime, secret_names.settings),
    )
    started = {table: values for table, values in recorded.config.items() if table != "environment"}
    config = {
        **started,
        **redact((), runtime, secret_names).config,
    }
    return planned, config


def _recorded_user_agent(config: Mapping[str, Any], path: Path) -> bool:
    try:
        policy = config.get("request_policy")
        if not isinstance(policy, dict) or type(policy.get("custom_user_agent")) is not bool:
            raise ValueError("request_policy needs a boolean custom_user_agent")
        custom: bool = policy["custom_user_agent"]
        if custom:
            crawl = config.get("crawl")
            if not isinstance(crawl, dict):
                raise ValueError("custom_user_agent needs recorded crawl settings")
            settings = CrawlSettings.model_validate({"header": crawl.get("header", [])})
            if sum(name.lower() == "user-agent" for name, _ in as_headers(settings.header)) != 1:
                raise ValueError("custom_user_agent needs one valid custom User-Agent")
        return custom
    except ValueError as error:
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} has invalid request policy metadata.",
            hint="Crawl again with this tool to record its request policy.",
            details={"file": str(path)},
        ) from error


def _with_subdomains(flags: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """--subdomains has no setting of its own: it is resolved into scope."""
    crawl_flags = dict(flags.get("crawl", {}))
    scope = crawl_flags.get("scope", "subdomains")
    if scope != "subdomains":
        raise OpenLinxError(
            OPTION_CONFLICT,
            f"--subdomains means --scope subdomains, so it cannot be given with --scope {scope}.",
            hint="Give --scope alone, or --subdomains alone.",
            details={"options": ["--subdomains", "--scope"]},
        )
    return {
        **{table: dict(values) for table, values in flags.items()},
        "crawl": {**crawl_flags, "scope": "subdomains"},
    }


def _seed_out_of_scope(seed: NormalizedUrl, decision: ScopeDecision) -> OpenLinxError:
    if decision.skip_reason == "url_too_long":
        return OpenLinxError(
            SEED_OUT_OF_SCOPE,
            f"The normalised Seed exceeds the {MAX_URL_LENGTH:,}-character URL limit.",
            hint="Use a shorter Seed.",
            details={"seed": seed},
        )
    why = (
        "it matches an --exclude pattern"
        if decision.skip_reason == "excluded"
        else "it matches no --include pattern"
    )
    return OpenLinxError(
        SEED_OUT_OF_SCOPE,
        f"The Seed {seed} is outside the Scope: {why}, so nothing would be crawled.",
        hint="Change the patterns, or give a Seed that the Scope holds.",
        details={"seed": seed},
    )


def _subfolder_is_root(seed: NormalizedUrl) -> OpenLinxError:
    path = url_path(seed)
    suggested: str | None = None
    if path == "/":
        hint = (
            f"Give a Seed inside a folder, such as {url_origin(seed)}/blog/, or leave out "
            "--scope subfolder to crawl the whole site."
        )
    else:
        suggested = f"{url_origin(seed)}{path}/"
        hint = f"Give {suggested} as the Seed, the folder's URL with its trailing slash."
    return OpenLinxError(
        SUBFOLDER_IS_ROOT,
        f"The folder of the Seed {seed} is the root, so --scope subfolder would crawl the "
        "whole site.",
        hint=hint,
        details={"seed": seed, "suggested_seed": suggested},
    )


def _invalid_seed(text: str, reason: InvalidUrlReason) -> OpenLinxError:
    details = {"reason": reason}
    if reason == "userinfo":
        # Never echoed: the user name and password would reach logs.
        return OpenLinxError(
            INVALID_URL,
            "The Seed holds a user name or password, which a crawled URL must not hold.",
            hint="Give the URL without them; use --auth user:password to send credentials.",
            details=details,
        )
    return OpenLinxError(
        INVALID_URL,
        f"The Seed {text} {_SEED_PROBLEMS[reason]}.",
        hint="Give an http or https URL, or a host such as site.test, which gets https://.",
        details=details,
    )
