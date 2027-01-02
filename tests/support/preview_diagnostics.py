"""Check decisions a caller can make from a dry run, allowing equivalent wording."""

import re


def assert_above_limit(message: str, known: int, limit: int) -> None:
    assert re.search(
        rf"\b{known} (?:distinct |unique )?URLs?,? "
        rf"(?:(?:are |is )?(?:above|over|greater than)|exceeds?) "
        rf"(?:--max-urls|the (?:URL )?limit of) {limit}\b",
        message,
        re.I,
    ), message


def assert_incomplete(explanation: str) -> None:
    assert re.search(
        r"\b(?:the (?:estimate|inventory) is (?:incomplete|partial)"
        r"|only part of the (?:inventory|estimate) was read)\b",
        explanation,
        re.I,
    ), explanation


def assert_network_hint(hint: str) -> None:
    assert re.match(
        r"(?:check|verify|restore) (?:your |the )?network (?:access|connection)\b", hint, re.I
    ), hint


def assert_workspace_hint(hint: str) -> None:
    assert re.match(
        r"(?:copy|transfer|move|add) (?:the |these )?(?:listed )?settings (?:into|to) ",
        hint,
        re.I,
    ), hint
    assert "openlinx.toml" in hint
    assert "Workspace" in hint
