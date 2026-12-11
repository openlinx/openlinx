"""Check Doctor's journal recommendation for paths independent of the host OS."""

from pathlib import PureWindowsPath


def test_network_drive_on_windows() -> None:
    from openlinx.diagnostics.wal import wal_check

    check = wal_check("auto", PureWindowsPath(r"\\fileserver\seo\site"))

    assert check.status == "warn"
    assert check.details == {"journal_mode": "delete", "setting": "auto"}
    assert "queries" in check.message.lower()
    assert "wait" in check.message.lower()
    assert check.hint is not None
    assert "--workspace" in check.hint
    assert "linx init" in check.hint
