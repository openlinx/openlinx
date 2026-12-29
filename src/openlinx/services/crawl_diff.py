"""Read a Crawl Diff in the caller's order with one snapshot per crawl file."""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from openlinx.crawl.urls import InvalidUrl, normalize_url
from openlinx.output.codes import INVALID_VALUE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.query.crawl_diff import Counts, DiffRow, compare, counts
from openlinx.query.diff_method import method
from openlinx.store.crawl_diff import Observation, observations, saved_rule
from openlinx.store.crawls import has_runs, last_run_id
from openlinx.store.reading import metadata_in, reading_selected
from openlinx.store.records import CrawlState
from openlinx.store.selection import select_path


@dataclass(frozen=True)
class CrawlDiffRequest:
    baseline: Path
    candidate: Path
    urls: tuple[str, ...]


@dataclass(frozen=True)
class CrawlSnapshot:
    id: str
    state: CrawlState


@dataclass(frozen=True, kw_only=True)
class CrawlDiff:
    baseline: CrawlSnapshot
    candidate: CrawlSnapshot
    rows: tuple[DiffRow, ...]
    counts: Counts


def _valid_key(url: str) -> bool:
    # Validate with the crawler, but never substitute its normal form for a lookup key.
    if "#" in url or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        return False
    if isinstance(normalize_url(url), InvalidUrl):
        return False
    authority = urlsplit(url).netloc
    suffix = authority.partition("]")[2]
    return not authority.endswith(":") and (not suffix or suffix.startswith(":"))


def crawl_diff(request: CrawlDiffRequest) -> CrawlDiff:
    if not request.urls:
        raise OpenLinxError(INVALID_VALUE, "A Crawl Diff needs at least one URL.")
    keys = tuple(sorted(set(request.urls)))
    if not all(map(_valid_key, keys)):
        raise OpenLinxError(
            INVALID_VALUE, "Expected absolute HTTP or HTTPS URLs without userinfo or fragments."
        )
    with (
        reading_selected(select_path(request.baseline)) as a,
        reading_selected(select_path(request.candidate)) as b,
    ):
        left = metadata_in(a)
        right = metadata_in(b)
        if left["id"] == right["id"]:
            raise OpenLinxError(INVALID_VALUE, "A Crawl Diff needs two different Crawl ids.")
        first = observations(a, keys)
        second = observations(b, keys)
        missing = Observation(coverage="absent")
        passes = (
            saved_rule(a, "noindex") if left.get("health_calculated_at") is not None else None,
            saved_rule(b, "noindex") if right.get("health_calculated_at") is not None else None,
        )
        complete = left["state"] == right["state"] == "completed"
        methods = (
            method(left, single_run=has_runs(a) and last_run_id(a) == 1),
            method(right, single_run=has_runs(b) and last_run_id(b) == 1),
        )
        rows = tuple(
            compare(
                url,
                first.get(url, missing),
                second.get(url, missing),
                passes,
                methods,
                complete=complete,
            )
            for url in keys
        )
        return CrawlDiff(
            baseline=CrawlSnapshot(left["id"], left["state"]),
            candidate=CrawlSnapshot(right["id"], right["state"]),
            rows=rows,
            counts=counts(rows),
        )
