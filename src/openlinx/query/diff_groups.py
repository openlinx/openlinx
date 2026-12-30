"""Share saved member sets across a Crawl Diff and count each represented pair once."""

from collections.abc import Mapping
from dataclasses import dataclass

from openlinx.query.crawl_diff import Membership, Reasons, rule_reason, unresolved_result
from openlinx.query.diff_population import definition, eligible
from openlinx.store.crawl_diff import Observation, SavedRule

type Members = tuple[str, ...]


@dataclass(frozen=True)
class GroupSide:
    pages: Mapping[str, Observation]
    sets: Mapping[str, Members | None]
    rule: SavedRule | None


@dataclass(frozen=True, slots=True)
class Group:
    urls: tuple[str, ...]
    membership: Membership


@dataclass(frozen=True, kw_only=True)
class GroupCounts:
    comparable: int
    own_unresolved: int
    peer_unresolved: int
    added: int
    removed: int
    appeared: int
    disappeared: int
    membership_changed: int
    same: int
    unresolved: int


@dataclass(frozen=True)
class GroupReport:
    rows: Mapping[str, Membership]
    groups: tuple[Group, ...]
    counts: GroupCounts


def _counts(rows: Mapping[str, Membership], groups: tuple[Group, ...]) -> GroupCounts:
    results = [group.membership.result for group in groups]
    return GroupCounts(
        comparable=sum(r.reason is None for r in rows.values()),
        own_unresolved=sum(r.member == url for url, r in rows.items()),
        peer_unresolved=sum(r.member is not None and r.member != url for url, r in rows.items()),
        added=sum(row.result == "appeared" for row in rows.values()),
        removed=sum(row.result == "disappeared" for row in rows.values()),
        appeared=results.count("appeared"),
        disappeared=results.count("disappeared"),
        membership_changed=results.count("membership_changed"),
        same=results.count("same"),
        unresolved=results.count("unknown") + results.count("method_changed"),
    )


def _members(side: GroupSide, url: str) -> Members | None:
    page = side.pages[url]
    policy = definition(side.rule)
    if page.content_hash is None or policy is None or not eligible(page, policy):
        return None
    return side.sets[page.content_hash]


def _problem(url: str, reasons: Reasons, left: GroupSide, right: GroupSide) -> str | None:
    issue = reasons.content or rule_reason(
        left.rule, right.rule, recognised=definition(left.rule) is not None
    )
    if issue:
        return issue
    a, b = left.pages[url], right.pages[url]
    if any(
        p.content_hash is None or p.indexability not in ("indexable", "non_indexable")
        for p in (a, b)
    ):
        return "unmeasured"
    if a.indexability != "indexable" or b.indexability != "indexable":
        return "ineligible"
    if _members(left, url) is None or _members(right, url) is None:
        return "inconsistent"
    return None


def _comparison(
    a: Members | None, b: Members | None, member: str | None, problems: Mapping[str, str]
) -> Membership:
    if member is not None:
        reason = problems[member]
        return Membership(
            baseline=a, candidate=b, result=unresolved_result(reason), member=member, reason=reason
        )
    if a is None or b is None:
        raise RuntimeError("Comparable Pages require two verified member sets.")
    if a == b:
        return Membership(baseline=a, candidate=b, result="same")
    if not b:
        return Membership(baseline=a, candidate=b, result="disappeared")
    if not a:
        return Membership(baseline=a, candidate=b, result="appeared")
    return Membership(baseline=a, candidate=b, result="membership_changed")


def compare_groups(
    keys: tuple[str, ...],
    left: GroupSide,
    right: GroupSide,
    issues: Mapping[str, Reasons],
) -> GroupReport:
    rows: dict[str, Membership] = {}
    represented: dict[tuple[int, int], list[str]] = {}
    problems = {
        url: reason
        for url, reasons in issues.items()
        if (reason := _problem(url, reasons, left, right))
    }
    # Resolve each group once, even when it splits into many distinct pairs.
    first_problem = {
        id(group): next((u for u in group if u in problems), None)
        for side in (left, right)
        for group in side.sets.values()
        if group
    }
    for url in keys:
        a = _members(left, url)
        b = _members(right, url)
        # Each side owns one tuple per group for the duration of this call.
        # Hashing the tuple itself for every URL would make a large group quadratic.
        if a or b:
            represented.setdefault((id(a), id(b)), []).append(url)
        else:
            rows[url] = _comparison(a, b, url if url in problems else None, problems)

    pairs = []
    for urls in represented.values():
        a = _members(left, urls[0])
        b = _members(right, urls[0])
        peer = min(
            (u for u in (first_problem.get(id(a)), first_problem.get(id(b))) if u), default=None
        )
        own = next((u for u in urls if u in problems), None)
        result = _comparison(a, b, own or peer, problems)
        pairs.append(Group(tuple(urls), result))
        for url in urls:
            problem = url if url in problems else peer
            rows[url] = result if problem == result.member else _comparison(a, b, problem, problems)
    groups = tuple(pairs)
    return GroupReport(rows, groups, _counts(rows, groups))
