"""Explain the Store journal decision for a new Crawl in the Workspace."""

from pathlib import PurePath

from openlinx.diagnostics.check import Check
from openlinx.naming import COMMAND_NAME
from openlinx.store.journal import choose_journal_mode
from openlinx.store.records import JournalSetting


def wal_check(setting: JournalSetting | None, location: PurePath | None) -> Check:
    """Use the Crawl's location policy without creating a Crawl file."""
    if setting is None or location is None:
        return Check(
            id="wal",
            status="warn",
            message="Journal mode is unknown. See the workspace check for the settings error.",
            hint=None,
            details={"journal_mode": None, "setting": None},
        )
    choice = choose_journal_mode(setting, location)
    details: dict[str, object] = {"journal_mode": choice.mode, "setting": setting}
    if choice.warning is not None:
        return Check(
            id="wal",
            status="warn",
            message=f"{choice.warning.message} Queries must wait while a Crawl writes.",
            hint=f"Use --workspace or {COMMAND_NAME} init to select a Workspace on a local disk.",
            details=details,
        )
    return Check(
        id="wal",
        status="ok",
        message=f"New Crawls in this Workspace use {choice.mode.upper()} journal mode.",
        hint=None,
        details=details,
    )
