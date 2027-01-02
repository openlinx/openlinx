"""Describe a resolved Crawl plan before any Workspace or Crawl is created."""

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from msgspec import to_builtins

from openlinx.clock import Clock
from openlinx.crawl.commandline import render_command
from openlinx.crawl.estimate import skipped_estimate
from openlinx.crawl.fetch.fetcher import FetcherFactory, aiohttp_fetcher
from openlinx.naming import SETTINGS_FILE_NAME
from openlinx.output.codes import (
    ESTIMATE_EXCEEDS_MAX_URLS,
    ESTIMATE_UNAVAILABLE,
    LIST_FROM_STDIN,
    SECRETS_REDACTED,
    SETTINGS_NOT_IN_COMMAND,
)
from openlinx.output.diagnostics import Diagnostic
from openlinx.services.crawl_planning import CrawlPlan
from openlinx.services.estimates import estimate_crawl
from openlinx.store.redaction import redact


def _keys(values: Mapping[str, Any], prefix: str = "") -> Iterator[str]:
    for name, value in values.items():
        key = prefix + name
        if isinstance(value, Mapping):
            yield from _keys(value, key + ".")
        else:
            yield key


def preview_crawl(
    plan: CrawlPlan,
    source: str | Path | tuple[str, ...],
    clock: Clock,
    *,
    detach: bool,
    estimate: bool = True,
    fetchers: FetcherFactory = aiohttp_fetcher,
) -> dict[str, Any]:
    request = plan.new_crawl
    recorded = redact((), request.config, request.secret_names)
    config = recorded.config
    warnings = list(plan.input_warnings)
    if source == Path("-"):
        warnings.append(
            Diagnostic.of(
                LIST_FROM_STDIN,
                "A dry run does not store the Seeds read from standard input.",
                "Pipe the original URLs to --list - on standard input, one Seed per line.",
            )
        )
    elif isinstance(source, Path):
        source = request.cwd / source
    crawl = config["crawl"]
    workspace_agent = plan.fetch_policy.custom_user_agent and plan.settings.user_agent is not None
    if workspace_agent:
        # A dedicated CLI value would override the custom header on Internal requests.
        crawl = {key: value for key, value in crawl.items() if key != "user_agent"}
    command = render_command(source, crawl, explicit_settings=plan.explicit_settings, detach=detach)
    if any(path[0] == "crawl" for path in recorded.hidden_settings):
        warnings.append(
            Diagnostic.of(
                SECRETS_REDACTED,
                "The command hides secret values with ***.",
                "Supply those values securely before running the command.",
            )
        )
    other = plan.loaded.root.model_dump(exclude={"crawl"}, exclude_defaults=True)
    keys = list(_keys(other))
    hint = f"Copy the listed settings into {SETTINGS_FILE_NAME} in the destination Workspace."
    if workspace_agent:
        keys.append("crawl.user_agent")
        hint += " Keep crawl.user_agent there so --header sets the Internal User-Agent."
    if keys:
        warnings.append(
            Diagnostic.of(
                SETTINGS_NOT_IN_COMMAND,
                "Some settings need to stay in the destination Workspace.",
                hint,
                {"keys": sorted(keys)},
            )
        )
    result = estimate_crawl(plan, clock, fetchers) if estimate else skipped_estimate()
    if result.network_unavailable:
        warnings.append(
            Diagnostic.of(
                ESTIMATE_UNAVAILABLE,
                "The preview received no HTTP response for the URL estimate.",
                "Check network access or use --dry-run --no-estimate to validate offline.",
            )
        )
    limit = plan.settings.max_urls
    known = result.known_urls
    if limit is not None and known > limit:
        warnings.append(
            Diagnostic.of(
                ESTIMATE_EXCEEDS_MAX_URLS,
                f"The inventory contains {known} distinct URLs, above --max-urls {limit}.",
                "Raise --max-urls or narrow the input before starting the Crawl.",
                {"urls": known, "max_urls": limit},
            )
        )
    return {
        "dry_run": True,
        "crawl_mode": request.crawl_mode,
        "config": config,
        "command": to_builtins(command),
        "estimate": to_builtins(result.estimate),
        "warnings": [warning.to_json() for warning in warnings],
    }
