"""Describe a resolved Crawl plan before any Workspace or Crawl is created."""

from typing import Any

from openlinx.services.crawl_planning import CrawlPlan
from openlinx.store.redaction import redact


def preview_crawl(plan: CrawlPlan) -> dict[str, Any]:
    request = plan.new_crawl
    config = redact((), request.config, request.secret_names).config
    return {
        "dry_run": True,
        "crawl_mode": request.crawl_mode,
        "config": config,
    }
