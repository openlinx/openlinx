"""Compose built-in Crawl hooks outside the crawl core."""

from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from openlinx.crawl.engine.hooks import Hooks, Pass, PassContext, UrlResult, handler
from openlinx.crawl.pages.preparation import InProcessExecutor, PageExecutor
from openlinx.extract.content_area import ContentArea
from openlinx.extract.link_handler import link_rows
from openlinx.extract.page_data import page_data_extractor
from openlinx.extract.page_handler import cookie_rows, page_rows
from openlinx.extract.page_links import PAGE_LINKS
from openlinx.extract.settings import ContentAreaSettings
from openlinx.rules.registry import RC1_RULES, RULES, uses_rc1_queries
from openlinx.store.health import record_health
from openlinx.store.issues import affected_urls_unit, materialise_issues
from openlinx.store.links import prepare_inlinks, publish_inlinks, stage_inlinks, write_links
from openlinx.store.pages import write_cookies, write_pages
from openlinx.store.reading import invalid_crawl_file
from openlinx.store.records import RecordedCrawl, ResponseHeaders
from openlinx.store.response_headers import write_response_headers
from openlinx.workspace.settings import Settings

# The installed catalogue supplies the SQL. Each Crawl records which Rule ids to run.
_RULE_UNITS = {rule.id: affected_urls_unit(rule) for rule in RULES}
_RC1_UNITS = {
    rule.id: affected_urls_unit(rule) if rule.rc1_sql is not None else _RULE_UNITS[rule.id]
    for rule in RC1_RULES
}


def default_hooks(settings: Settings | None = None) -> Hooks:
    """Register built-in hooks here with configs from the Crawl's loaded settings, or their
    defaults when no settings are supplied."""
    area = ContentArea() if settings is None else settings.table(ContentAreaSettings).content_area()
    return _hooks(area)


def recorded_content_area(config: Mapping[str, Any], path: Path) -> ContentArea:
    """Validate extractor settings at the Crawl file boundary, including older files."""
    try:
        return ContentAreaSettings.model_validate(config.get("content_area", {})).content_area()
    except ValidationError as error:
        raise invalid_crawl_file(path) from error


def recorded_hooks(recorded: RecordedCrawl, path: Path) -> Hooks:
    """Build the same extractors using saved settings, independently of Workspace changes."""
    return _hooks(
        recorded_content_area(recorded.config, path),
        rc1_http=uses_rc1_queries(recorded.rule_queries),
    )


def _hooks(area: ContentArea, *, rc1_http: bool = False) -> Hooks:
    return Hooks(
        extractors=(page_data_extractor(area), PAGE_LINKS),
        handlers=(
            handler("pages", partial(page_rows, rc1_http=rc1_http), write_pages),
            handler("cookies", cookie_rows, write_cookies),
            handler("links", link_rows, write_links),
            handler("response_headers", _response_headers, write_response_headers),
        ),
        passes=(
            Pass("inlinks", count_inlinks),
            Pass("issues", partial(_materialise_and_score, rc1_http=rc1_http)),
        ),
    )


async def _materialise_and_score(context: PassContext, *, rc1_http: bool) -> None:
    """Write Health after all the Issue rows are available inside the Writer."""
    await materialise_issues(context.writer, _RC1_UNITS if rc1_http else _RULE_UNITS)
    await context.writer.run_async(record_health(context.clock.now()))


def _response_headers(result: UrlResult) -> tuple[ResponseHeaders, ...]:
    if result.response is None:
        return ()
    return (ResponseHeaders(url_id=result.url_id, headers=result.response.headers),)


async def count_inlinks(context: PassContext) -> None:
    """Publish all inlinks before the following Pass starts."""
    pages_200, ranges = await context.writer.run_async(prepare_inlinks)
    for first, last in ranges:
        await context.writer.run_async(stage_inlinks(first, last, pages_200))
    await context.writer.run_async(publish_inlinks, commit=True)


def in_process_page_executor() -> PageExecutor:
    """Prepare Pages in the Crawl process for a reference run."""
    return InProcessExecutor()


def default_page_executor() -> PageExecutor:
    """Build the parse pool without loading worker code on the CLI startup path."""
    from openlinx.crawl.pages.parse_pool import PoolExecutor, default_workers

    return PoolExecutor(default_workers())
