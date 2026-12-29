"""Read a Crawl Diff in the caller's order with one snapshot per crawl file."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from openlinx.crawl.urls import InvalidUrl, normalize_url
from openlinx.output.codes import INVALID_VALUE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.crawl_diff import Observation, observations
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


@dataclass(frozen=True, slots=True, kw_only=True)
class DiffRow:
    url: str
    baseline: Observation
    candidate: Observation
    http: Literal["same", "changed", "unknown"]


@dataclass(frozen=True)
class CrawlDiff:
    baseline: CrawlSnapshot
    candidate: CrawlSnapshot
    rows: tuple[DiffRow, ...]


def _row(url: str, a: Observation, b: Observation) -> DiffRow:
    return DiffRow(
        url=url,
        baseline=a,
        candidate=b,
        http=(
            "unknown"
            if a.status_code is None or b.status_code is None
            else "same"
            if a.status_code == b.status_code
            else "changed"
        ),
    )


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
        return CrawlDiff(
            CrawlSnapshot(left["id"], left["state"]),
            CrawlSnapshot(right["id"], right["state"]),
            tuple(_row(url, first.get(url, missing), second.get(url, missing)) for url in keys),
        )
