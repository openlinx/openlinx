"""Turn sitemap responses into frontier entries and settle Scope before Page preparation."""

import asyncio
import re
from dataclasses import dataclass

from openlinx.crawl.engine.context import CrawlContext
from openlinx.crawl.engine.crawl_warnings import sitemap_failed, sitemap_too_large
from openlinx.crawl.engine.hooks import UrlResponse, UrlResult
from openlinx.crawl.engine.seed_chain import start_pages
from openlinx.crawl.engine.tasks import Run
from openlinx.crawl.scope import ScopeRules, input_scope
from openlinx.crawl.sitemap_input import Sitemap, SitemapProblem, read_sitemap
from openlinx.crawl.urls import InvalidUrl, NormalizedUrl, Seed, normalize_url
from openlinx.store.crawls import record_sitemap_scope
from openlinx.store.records import NewUrl
from openlinx.store.urls import sitemap_seeds

INDEX_LEVELS = 3


@dataclass(frozen=True, slots=True)
class SitemapEntries:
    listed: tuple[Seed, ...] = ()
    children: tuple[NewUrl, ...] = ()


def _entries(
    body: bytes, depth: int, scope: ScopeRules, strip_params: re.Pattern[str] | None
) -> SitemapEntries | SitemapProblem:
    document = read_sitemap(body)
    if not isinstance(document, Sitemap):
        return document
    # Treat a text error page returned with HTTP 200 as a failed input.
    entries = tuple(
        Seed(given, key)
        for given in document.locations
        if not isinstance(key := normalize_url(given, strip_params), InvalidUrl)
    )
    if document.locations and not entries:
        return "invalid"
    if document.kind == "urlset":
        return SitemapEntries(listed=entries)
    if depth >= INDEX_LEVELS:
        return SitemapEntries()
    children = []
    for entry in entries:
        decision = scope.decide(entry.url)
        children.append(
            NewUrl(
                url=entry.url,
                is_internal=decision.is_internal,
                in_scope=decision.in_scope,
                discovered_via="sitemap_index",
            )
        )
    return SitemapEntries(children=tuple(children))


async def sitemap_entries(
    context: CrawlContext, result: UrlResult, response: UrlResponse, body: bytes
) -> SitemapEntries:
    if response.status_code != 200:
        warning = sitemap_failed(result.url, f"HTTP {response.status_code}")
    elif response.size_bytes is None:
        warning = sitemap_failed(result.url, "incomplete or unsupported HTTP body")
    else:
        # Keep Stop and progress responsive during decompression and URL normalisation.
        with context.clock.off_loop():
            entries = await asyncio.to_thread(
                _entries, body, result.crawl_depth, context.planned_scope, context.strip_params
            )
        if isinstance(entries, SitemapEntries):
            return entries
        warning = (
            sitemap_too_large(result.url)
            if entries == "too_large"
            else sitemap_failed(result.url, "invalid document")
        )
    context.warnings.warn(warning)
    return SitemapEntries()


def _settled(
    spellings: tuple[str, ...],
    keys: dict[str, NormalizedUrl],
    planned: ScopeRules,
    strip_params: re.Pattern[str] | None,
) -> tuple[tuple[NormalizedUrl, ...], ScopeRules]:
    # Reuse the stored URL when the first spelling is already normalised.
    listed = []
    for given in spellings:
        key = keys.get(given) or normalize_url(given, strip_params)
        if isinstance(key, InvalidUrl):
            raise RuntimeError("A sitemap Seed was invalid after admission.")
        listed.append(key)
    scope = input_scope(
        listed, scope=planned.mode, include=planned.include, exclude=planned.exclude
    )
    # Files and skipped Seeds contribute hosts to Scope but cannot answer Page probes.
    eligible = tuple(
        seed for seed in listed if seed in keys and scope.decide(seed).skip_reason is None
    )
    return eligible, scope


async def settle_sitemaps(run: Run, answered: NormalizedUrl | None) -> NormalizedUrl | None:
    """Publish one Scope for the completed set, including files read by previous runs."""
    context = run.context
    spellings, keys = await context.writer.run_async(sitemap_seeds)
    if not spellings:
        # Leave the input Scope intact. There are no Pages to prepare.
        return None
    with context.clock.off_loop():
        eligible, scope = await asyncio.to_thread(
            _settled, spellings, keys, context.planned_scope, context.strip_params
        )
    run.pause.set_seeds(eligible, answered if answered in eligible else None)
    run.seed_chain.scope = scope
    changed_hosts = scope.seed_hosts != context.planned_scope.seed_hosts
    await context.writer.run_async(
        record_sitemap_scope(scope.to_json(), scope.reclassify, changed_hosts=changed_hosts),
        commit=True,
    )
    await start_pages(context, scope)
    return next(iter(eligible), None)
