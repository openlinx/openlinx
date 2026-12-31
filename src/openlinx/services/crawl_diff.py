"""Read a Crawl Diff in the caller's order with one snapshot per crawl file."""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from openlinx.crawl.urls import InvalidUrl, normalize_url
from openlinx.output.codes import INVALID_VALUE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.query.crawl_diff import Counts, DiffRow, compare, counts, reasons
from openlinx.query.diff_groups import Group, GroupCounts, GroupSide, compare_groups
from openlinx.query.diff_method import method
from openlinx.query.diff_population import verified_groups
from openlinx.store.crawl_diff import observations, population, reading_evidence, saved_pass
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
    groups: tuple[Group, ...]
    duplicates: GroupCounts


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
        with reading_evidence(request.baseline):
            first = observations(a, keys)
            first_pass = saved_pass(a, available=left.get("health_calculated_at") is not None)
            first_method = method(left, single_run=has_runs(a) and last_run_id(a) == 1)
            before = verified_groups(population(a, first.values()), first_pass.duplicates)
        with reading_evidence(request.candidate):
            second = observations(b, keys)
            second_pass = saved_pass(b, available=right.get("health_calculated_at") is not None)
            second_method = method(right, single_run=has_runs(b) and last_run_id(b) == 1)
            after = verified_groups(population(b, second.values()), second_pass.duplicates)
        complete = left["state"] == right["state"] == "completed"
        methods = first_method, second_method
        peers = {
            url
            for side in (before, after)
            for members in side.values()
            if members
            for url in members
        }
        extra = tuple(peers.difference(keys))
        for path, connection, pages, known, rule in (
            (request.baseline, a, first, before, first_pass.duplicates),
            (request.candidate, b, second, after, second_pass.duplicates),
        ):
            with reading_evidence(path):
                pages.update(observations(connection, extra))
                more = population(connection, (pages[k] for k in extra), known)
                known.update(verified_groups(more, rule))
        issues = {
            url: reasons(url, first[url], second[url], methods, complete=complete) for url in first
        }
        groups = compare_groups(
            keys,
            GroupSide(first, before, first_pass.duplicates),
            GroupSide(second, after, second_pass.duplicates),
            issues,
        )
        rows = tuple(
            compare(
                url,
                first[url],
                second[url],
                (first_pass.noindex, second_pass.noindex),
                issues[url],
                duplicates=groups.rows[url],
            )
            for url in keys
        )
        return CrawlDiff(
            baseline=CrawlSnapshot(left["id"], left["state"]),
            candidate=CrawlSnapshot(right["id"], right["state"]),
            rows=rows,
            counts=counts(rows),
            groups=groups.groups,
            duplicates=groups.counts,
        )
