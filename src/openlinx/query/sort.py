"""Represent an ordered column of a Crawl query."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SortKey:
    """One resolved column and its direction in the query's sort order."""

    column: str
    descending: bool = False
