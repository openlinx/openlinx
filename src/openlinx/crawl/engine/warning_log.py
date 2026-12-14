"""Retain each Crawl warning according to its code's deduplication policy."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from openlinx.crawl.urls import NormalizedUrl, hostname_key
from openlinx.output.codes import ROBOTS_UNREACHABLE, warning_policy_for
from openlinx.output.diagnostics import Diagnostic
from openlinx.output.reporter import Reporter


def _warning_key(diagnostic: Diagnostic, detail: str) -> tuple[str, object]:
    value: object = diagnostic.details.get(detail)
    if diagnostic.code == ROBOTS_UNREACHABLE.code and isinstance(value, str):
        # Both new and recorded warnings carry the spelling from the Origin.
        value = hostname_key(value)
    return diagnostic.code, value


@dataclass(frozen=True, slots=True)
class _Pauses:
    """Where network_paused is kept, how many pauses and how many seconds in all."""

    index: int
    count: int
    seconds: float


class WarningLog:
    """The Crawl's Reporter: passes everything on, and keeps the warnings for the result.

    A continuing run's log starts from the warnings its earlier runs stored, without writing
    them again: a warning kept once stays once over the Crawl's life, and a counted one adds
    up (020-add-crawl-core D10)."""

    def __init__(self, reporter: Reporter, earlier: Sequence[Diagnostic] = ()) -> None:
        self._reporter = reporter
        self._warnings: list[Diagnostic] = []
        self._written: dict[tuple[str, object], int] = {}
        # By code: where a counted warning is kept, and how many URLs it affected so far.
        self._counted: dict[str, tuple[int, int]] = {}
        self._pauses: _Pauses | None = None
        for diagnostic in earlier:
            self._restore(diagnostic)

    def _restore(self, diagnostic: Diagnostic) -> None:
        policy = warning_policy_for(diagnostic.code)
        # How one run ended, not what the site did: a run that ends so again writes it anew.
        if policy is not None and policy.kept == "run":
            return
        index = len(self._warnings)
        self._warnings.append(diagnostic)
        if policy is None:
            return  # Keep older warning codes as they were stored.
        details = diagnostic.details
        if policy.kept == "pauses":
            self._pauses = _Pauses(index, details["count"], details["total_seconds"])
        elif policy.kept == "counted":
            self._counted[diagnostic.code] = (index, details["count"])
        elif policy.once_per is not None:
            self._written[_warning_key(diagnostic, policy.once_per)] = index

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        warnings = list(self._warnings)
        for index, count in self._counted.values():
            kept = warnings[index]
            warnings[index] = replace(kept, details={**kept.details, "count": count})
        if (pauses := self._pauses) is not None:
            kept = warnings[pauses.index]
            details = {
                **kept.details,
                "count": pauses.count,
                "total_seconds": round(pauses.seconds, 3),
            }
            warnings[pauses.index] = replace(kept, details=details)
        return tuple(warnings)

    def warn(self, diagnostic: Diagnostic) -> None:
        self._write(diagnostic)

    def count(self, diagnostic: Diagnostic, url: NormalizedUrl) -> None:
        """Counts one more URL for a counted warning; only the first is written to stderr."""
        counted = self._counted.get(diagnostic.code)
        if counted is not None:
            index, count = counted
            self._counted[diagnostic.code] = (index, count + 1)
            return
        first = replace(diagnostic, details={**diagnostic.details, "count": 1, "first_url": url})
        self._counted[diagnostic.code] = (self._keep(first), 1)

    def pause_began(self, diagnostic: Diagnostic) -> None:
        """Counts one more pause for network_paused, which counts pauses, not URLs; only the
        first is written to stderr, as it begins."""
        if self._pauses is not None:
            self._pauses = replace(self._pauses, count=self._pauses.count + 1)
            return
        details = {**diagnostic.details, "count": 1, "total_seconds": 0.0}
        first = replace(diagnostic, details=details)
        self._pauses = _Pauses(self._keep(first), 1, 0.0)

    def pause_ended(self, seconds: float) -> None:
        if self._pauses is None:
            raise RuntimeError("a network pause ended that never began")
        self._pauses = replace(self._pauses, seconds=self._pauses.seconds + seconds)

    def _write(self, diagnostic: Diagnostic) -> int:
        """Where the warning is kept: one already written for the detail its code names is
        kept once."""
        policy = warning_policy_for(diagnostic.code)
        if policy is None or policy.once_per is None:
            return self._keep(diagnostic)
        key = _warning_key(diagnostic, policy.once_per)
        index = self._written.get(key)
        if index is None:
            index = self._written[key] = self._keep(diagnostic)
        return index

    def _keep(self, diagnostic: Diagnostic) -> int:
        self._warnings.append(diagnostic)
        self._reporter.warn(diagnostic)
        return len(self._warnings) - 1

    def event(self, name: str, **data: Any) -> None:
        self._reporter.event(name, **data)
