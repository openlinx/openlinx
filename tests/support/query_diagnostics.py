"""Check recovery actions in query diagnostics whose wording can change."""

import re

_SAME_QUERY = r"(?:repeat|rerun|run|restart) (?:the )?same query"
_OMIT_CURSOR = r"(?:omit|drop|remove) (?:--cursor|`--cursor`)"
_RESTART_QUERY = re.compile(
    rf"(?:{_SAME_QUERY} (?:without (?:--cursor|`--cursor`)|(?:and |but )?{_OMIT_CURSOR})"
    rf"|{_OMIT_CURSOR} and {_SAME_QUERY})\.?",
    re.IGNORECASE,
)


def assert_cursor_restart_hint(hint: str | None) -> None:
    assert hint is not None
    assert _RESTART_QUERY.fullmatch(hint.strip()), hint
