"""Qualify saved Page observations independently in a Crawl Diff."""

from dataclasses import dataclass
from typing import Literal

from openlinx.query.diff_method import Method, differences
from openlinx.rules.directives import NOINDEX
from openlinx.store.crawl_diff import Observation, SavedRule

_NOINDEX = SavedRule(NOINDEX.applies_to, "{}", NOINDEX.reproduce_sql)


@dataclass(frozen=True, slots=True, kw_only=True)
class Measurement[T]:
    baseline: T | None
    candidate: T | None
    result: Literal["same", "changed", "added", "removed", "unknown", "method_changed"]
    reason: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Membership:
    baseline: tuple[str, ...] | None
    candidate: tuple[str, ...] | None
    result: Literal[
        "same", "disappeared", "appeared", "membership_changed", "unknown", "method_changed"
    ]
    reason: str | None = None
    member: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DiffRow:
    url: str
    baseline: Observation
    candidate: Observation
    http: Literal["same", "changed", "unknown"]
    noindex: Measurement[bool]
    canonical: Measurement[tuple[int, str | None]]
    content_hash: Measurement[str]
    duplicates: Membership


@dataclass(frozen=True, kw_only=True)
class Counts:
    requested: int
    measured_twice: int
    added: int
    removed: int
    unresolved: int


def counts(rows: tuple[DiffRow, ...]) -> Counts:
    return Counts(
        requested=len(rows),
        measured_twice=sum(r.baseline.coverage == r.candidate.coverage == "measured" for r in rows),
        added=sum(r.noindex.result == "added" for r in rows),
        removed=sum(r.noindex.result == "removed" for r in rows),
        unresolved=sum(r.noindex.result in ("unknown", "method_changed") for r in rows),
    )


def _canonical(side: Observation) -> tuple[int, str | None] | None:
    if side.canonical_count is None:
        return None
    return side.canonical_count, side.canonical_url


def unresolved_result(reason: str) -> Literal["method_changed", "unknown"]:
    changed = reason in (
        "crawl_mode",
        "scope",
        "strip_params",
        "ignore_robots",
        "robots_user_agent",
        "user_agent",
        "request_headers",
        "content_area",
        "rule_definition",
    )
    return "method_changed" if changed else "unknown"


def _unresolved[T](left: T | None, right: T | None, reason: str) -> Measurement[T]:
    return Measurement(
        baseline=left,
        candidate=right,
        result=unresolved_result(reason),
        reason=reason,
    )


def _values[T](left: T | None, right: T | None, reason: str | None) -> Measurement[T]:
    if reason:
        return _unresolved(left, right, reason)
    if left is None or right is None:
        return Measurement(baseline=left, candidate=right, result="unknown", reason="unmeasured")
    return Measurement(
        baseline=left, candidate=right, result="same" if left == right else "changed"
    )


def _has_flags(side: Observation) -> bool:
    return side.meta_robots_noindex in (0, 1) and side.x_robots_tag_noindex in (0, 1)


def _membership(side: Observation, available: bool) -> bool | None:
    if not available or side.coverage != "measured":
        return None
    expected = int(bool(side.meta_robots_noindex or side.x_robots_tag_noindex))
    if not _has_flags(side) or side.noindex_hits != expected:
        return None
    return bool(side.noindex_hits)


def rule_reason(a: SavedRule | None, b: SavedRule | None, *, recognised: bool) -> str | None:
    if a is None or b is None:
        return "rule_unavailable"
    if a != b:
        return "rule_definition"
    return None if recognised else "unmeasured"


def _noindex(
    a: Observation,
    b: Observation,
    passes: tuple[SavedRule | None, SavedRule | None],
    reason: str | None,
) -> Measurement[bool]:
    left = _membership(a, passes[0] == _NOINDEX)
    right = _membership(b, passes[1] == _NOINDEX)
    reason = reason or rule_reason(*passes, recognised=passes[0] == _NOINDEX)
    if reason:
        return _unresolved(left, right, reason)
    if not _has_flags(a) or not _has_flags(b):
        reason = "unmeasured"
    elif left is None or right is None:
        reason = "inconsistent"
    if reason:
        return _unresolved(left, right, reason)
    return Measurement(
        baseline=left,
        candidate=right,
        result="same" if left == right else "added" if right else "removed",
    )


@dataclass(frozen=True, slots=True)
class Reasons:
    page: str | None
    content: str | None


def reasons(
    url: str,
    a: Observation,
    b: Observation,
    methods: tuple[Method, Method],
    *,
    complete: bool,
) -> Reasons:
    if not complete:
        return Reasons("incomplete_crawl", "incomplete_crawl")
    if a.coverage != "measured" or b.coverage != "measured":
        return Reasons("coverage", "coverage")
    return Reasons(*differences(url, *methods))


def compare(
    url: str,
    a: Observation,
    b: Observation,
    passes: tuple[SavedRule | None, SavedRule | None],
    issues: Reasons,
    duplicates: Membership,
) -> DiffRow:
    http: Literal["same", "changed", "unknown"] = "unknown"
    if a.status_code is not None and b.status_code is not None:
        http = "same" if a.status_code == b.status_code else "changed"
    return DiffRow(
        url=url,
        duplicates=duplicates,
        baseline=a,
        candidate=b,
        http=http,
        noindex=_noindex(a, b, passes, issues.page),
        canonical=_values(_canonical(a), _canonical(b), issues.page),
        content_hash=_values(a.content_hash, b.content_hash, issues.content),
    )
