"""Bind diagnostics and user-facing errors to registered codes."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from openlinx.output.codes import DiagnosticCode, Level, warning_policy_for


@dataclass(frozen=True, kw_only=True)
class Diagnostic:
    level: Level
    code: str
    message: str
    hint: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def of(
        cls,
        code: DiagnosticCode,
        message: str,
        hint: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> "Diagnostic":
        return cls(
            level=code.level,
            code=code.code,
            message=message,
            hint=hint,
            details=dict(details or {}),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "details": dict(self.details),
        }


def decode_recorded_warnings(data: str) -> tuple[Diagnostic, ...]:
    """Read warning envelopes and the details a later run uses to retain them."""
    from msgspec.json import decode

    warnings = decode(data, type=tuple[Diagnostic, ...])
    for warning in warnings:
        policy = warning_policy_for(warning.code)
        if policy is None:
            continue
        details = warning.details
        if policy.kept in ("counted", "pauses") and type(details.get("count")) is not int:
            raise ValueError("a retained warning needs an integer count")
        if policy.kept == "pauses" and type(details.get("total_seconds")) not in (int, float):
            raise ValueError("a retained pause warning needs numeric total_seconds")
        if policy.once_per is not None and isinstance(details.get(policy.once_per), (dict, list)):
            raise ValueError("a retained warning needs a scalar deduplication detail")
    return warnings


class OpenLinxError(Exception):
    def __init__(
        self,
        code: DiagnosticCode,
        message: str,
        hint: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        if code.exit_code is None:
            raise TypeError(f"{code.code} is a {code.level}, not an error.")
        super().__init__(message)
        self.exit_code = code.exit_code
        self.diagnostic = Diagnostic.of(code, message, hint, details)

    @property
    def code(self) -> str:
        return self.diagnostic.code


@dataclass(frozen=True)
class Outcome:
    """A result that describes a failed outcome: it is printed, then its error ends the run."""

    result: Any
    error: OpenLinxError
