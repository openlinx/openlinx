"""Group the dependencies shared by a Crawl's engine tasks."""

import re
from dataclasses import dataclass

from openlinx.clock import Clock
from openlinx.crawl.engine.hooks import Hooks
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.engine.warning_log import WarningLog
from openlinx.crawl.fetch.fetcher import Fetcher, FetchPolicy
from openlinx.crawl.pages.preparation import PageExecutor
from openlinx.crawl.scope import ScopeRules
from openlinx.crawl.settings import CrawlSettings
from openlinx.store.records import CrawlFile, CrawlMode
from openlinx.store.redaction import SecretValues
from openlinx.store.writer import CrawlWriter


@dataclass(frozen=True, kw_only=True)
class CrawlContext:
    crawl_file: CrawlFile
    crawl_mode: CrawlMode
    settings: CrawlSettings
    # The Scope the Crawl was planned with; the current one is the Seed chain's.
    planned_scope: ScopeRules
    # --strip-params, compiled once: the Seed, the engine and page preparation share it.
    strip_params: re.Pattern[str] | None
    clock: Clock
    warnings: WarningLog
    writer: CrawlWriter
    fetcher: Fetcher
    # The Fetcher's settings, whose timeout the watchdog outlasts.
    fetch_policy: FetchPolicy
    pages: PageExecutor
    hooks: Hooks
    stop: StopSignal
    # Redacted from the text of a hook's error before the warning is written.
    secrets: SecretValues
