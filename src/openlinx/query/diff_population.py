"""Verify saved Exact Duplicate groups against the full population of matching Pages."""

import json
from typing import Literal

from openlinx.rules.content import EXACT_DUPLICATE
from openlinx.store.crawl_diff import GroupPage, Observation, Population, SavedRule

type Definition = Literal["rc1", "current"]


def definition(rule: SavedRule | None) -> Definition | None:
    if rule is None or rule.applies_to != EXACT_DUPLICATE.applies_to or rule.thresholds != "{}":
        return None
    if rule.reproduce_sql == EXACT_DUPLICATE.reproduce_sql:
        return "current"
    if rule.reproduce_sql == EXACT_DUPLICATE.rc1_sql:
        return "rc1"
    return None


def eligible(page: GroupPage | Observation, policy: Definition) -> bool:
    # Preserve the population of the recorded Rule even for a partial Page.
    return (
        page.parsed == 1
        and page.indexability == "indexable"
        and (policy == "rc1" or page.status_code not in (None, 204, 205, 206, 304))
    )


def _detail(raw: str | None) -> tuple[set[str], int | None]:
    if not isinstance(raw, str):
        return set(), None
    try:
        # Keep all claims even if another key makes the object ambiguous.
        pairs = json.loads(raw, object_pairs_hook=tuple)
    except (ValueError, RecursionError):
        return set(), None
    if not isinstance(pairs, tuple):
        return set(), None
    claims = {v for k, v in pairs if k == "content_hash" and isinstance(v, str)}
    fields = dict(pairs)
    size = fields.get("pages")
    if len(fields) != len(pairs) or type(size) is not int:
        return claims, None
    return claims, size


def verified_groups(
    source: Population, rule: SavedRule | None
) -> dict[str, tuple[str, ...] | None]:
    policy = definition(rule)
    if policy is None:
        return dict.fromkeys(source.hashes, None)
    candidates: dict[str, set[str]] = {h: set() for h in source.hashes}
    invalid: set[str] = set()
    for page in source.pages:
        if (
            page.url is None
            or page.parsed not in (0, 1)
            or page.indexability not in ("indexable", "non_indexable")
        ):
            invalid.add(page.content_hash)
        elif eligible(page, policy):
            candidates[page.content_hash].add(page.url)
    saved: dict[str, set[str]] = {h: set() for h in source.hashes}
    for hit in source.hits:
        value = hit.content_hash
        claims, size = _detail(hit.detail)
        # A hit can contradict a selected group even if its own Page is gone.
        invalid.update(h for h in claims if h in source.hashes and h != value)
        if value is not None and value in source.hashes:
            if (
                hit.url is None
                or hit.url in saved[value]
                or claims != {value}
                or size != len(candidates[value])
            ):
                invalid.add(value)
            else:
                saved[value].add(hit.url)
    groups: dict[str, tuple[str, ...] | None] = {}
    for value, expected in candidates.items():
        members = saved[value]
        expected_hits = expected if len(expected) > 1 else set()
        if value in invalid or members != expected_hits:
            groups[value] = None
        else:
            groups[value] = tuple(sorted(members))
    return groups
