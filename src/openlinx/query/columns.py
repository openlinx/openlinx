"""Report unknown query columns with suggestions from the selected view."""

from collections.abc import Iterable
from difflib import get_close_matches

from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import UNKNOWN_COLUMN
from openlinx.output.diagnostics import OpenLinxError


def unknown_column(name: str, available: Iterable[str]) -> OpenLinxError:
    """Rank names without regard to case, then show the view's published spelling."""
    columns = {column.lower(): column for column in available}
    matches = get_close_matches(name.lower(), columns, n=5)
    return OpenLinxError(
        UNKNOWN_COLUMN,
        f"The queried view has no column {name!r}.",
        hint=f"Use {COMMAND_NAME} schema to list available columns.",
        details={"suggestions": [columns[match] for match in matches]},
    )
