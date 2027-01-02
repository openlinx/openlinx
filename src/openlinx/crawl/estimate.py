"""Describe a Crawl estimate separately from the work of gathering its inputs."""

from collections.abc import Set
from dataclasses import dataclass
from typing import Literal

import msgspec

from openlinx.crawl.urls import NormalizedUrl

_FOLLOW = (
    "A Follow links Crawl usually finds more Pages than its sitemaps list. "
    "It also requests Resources and External URLs."
)


class Estimate(msgspec.Struct, frozen=True, kw_only=True):
    urls: int | None
    basis: Literal["sitemaps", "list", "none"]
    confidence: Literal["high", "medium", "low", "none"]
    urls_listed: int = 0
    sitemaps_read: int = 0
    sitemaps_failed: int = 0
    explanation: str


@dataclass(frozen=True, slots=True)
class EstimateResult:
    estimate: Estimate
    known_urls: int
    network_unavailable: bool = False


def skipped_estimate() -> EstimateResult:
    return EstimateResult(
        Estimate(
            urls=None,
            basis="none",
            confidence="none",
            explanation="The URL estimate was disabled with --no-estimate. " + _FOLLOW,
        ),
        0,
    )


def list_estimate(urls: int, listed: int) -> EstimateResult:
    estimate = Estimate(
        urls=urls,
        basis="list",
        confidence="high",
        urls_listed=listed,
        explanation="The list counts distinct valid Seeds. " + _FOLLOW,
    )
    return EstimateResult(estimate, urls)


def sitemap_estimate(
    *,
    urls: Set[NormalizedUrl],
    requested: Set[NormalizedUrl],
    sitemap_mode: bool,
    listed: int,
    read: int,
    failed: int,
    limited: bool,
    network_unavailable: bool,
) -> EstimateResult:
    known = len(urls)
    explanation = _FOLLOW
    if sitemap_mode:
        # A file, including a redirect hop, can itself be a Seed. Only subtract
        # from the smaller request set so we never copy a large list of Seeds.
        known += len(requested - urls)
    if network_unavailable:
        explanation = "No HTTP response arrived. The Crawl size is unknown. " + _FOLLOW
    elif sitemap_mode:
        explanation = (
            f"The URL limit covers {known} distinct URLs including sitemap files and "
            f"their redirects. Only listed URLs contribute to the estimate. {_FOLLOW}"
        )
    if limited or failed:
        explanation += " The estimate is incomplete."
        if limited:
            explanation += " Reading stopped at a sitemap limit."
        if failed:
            explanation += " One or more sitemaps failed."
    basis = bool(read or sitemap_mode) and not network_unavailable
    confidence: Literal["high", "medium", "low", "none"] = "high" if sitemap_mode else "medium"
    if not basis:
        confidence = "none"
    elif failed or limited:
        confidence = "low"
    estimate = Estimate(
        urls=len(urls) if basis else None,
        basis="sitemaps" if basis else "none",
        confidence=confidence,
        urls_listed=listed,
        sitemaps_read=read,
        sitemaps_failed=failed,
        explanation=explanation,
    )
    return EstimateResult(estimate, known, network_unavailable)
