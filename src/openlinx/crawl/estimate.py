"""Describe a Crawl estimate separately from the work of gathering its inputs."""

from dataclasses import dataclass
from typing import Literal

_FOLLOW = (
    "A Follow links Crawl usually finds more Pages than its sitemaps list. "
    "It also requests Resources and External URLs."
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Estimate:
    urls: int | None
    basis: Literal["sitemaps", "list", "none"]
    confidence: Literal["high", "medium", "low", "none"]
    urls_listed: int = 0
    sitemaps_read: int = 0
    sitemaps_failed: int = 0
    explanation: str


def list_estimate(urls: int, listed: int) -> Estimate:
    return Estimate(
        urls=urls,
        basis="list",
        confidence="high",
        urls_listed=listed,
        explanation="The list counts distinct valid Seeds. " + _FOLLOW,
    )


def sitemap_estimate(*, urls: int, listed: int, read: int, failed: int, limited: bool) -> Estimate:
    explanation = _FOLLOW
    if limited or failed:
        explanation += " The estimate is incomplete."
        if limited:
            explanation += " Reading stopped at a sitemap limit."
        if failed:
            explanation += " One or more sitemaps failed."
    return Estimate(
        urls=urls if read else None,
        basis="sitemaps" if read else "none",
        confidence=("low" if failed or limited else "medium") if read else "none",
        urls_listed=listed,
        sitemaps_read=read,
        sitemaps_failed=failed,
        explanation=explanation,
    )
