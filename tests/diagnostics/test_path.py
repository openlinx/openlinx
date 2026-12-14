"""Verify the PATH check over a measured executable and version."""

from openlinx.diagnostics.path import path_check


def test_a_different_linx_comes_first() -> None:
    check = path_check(
        command_path="/opt/old/bin/linx", command_version="0.0.1", running_version="0.2.0"
    )

    assert check.status == "warn"
    assert "/opt/old/bin/linx" in check.message
    assert "0.0.1" in check.message
    assert check.details == {"command_path": "/opt/old/bin/linx", "command_version": "0.0.1"}


def test_a_matching_linx_on_path_passes() -> None:
    check = path_check(
        command_path="/opt/matching/bin/linx", command_version="0.2.0", running_version="0.2.0"
    )

    assert (check.status, check.hint) == ("ok", None)


def test_a_linx_without_a_readable_version_warns() -> None:
    check = path_check(
        command_path="/opt/broken/bin/linx", command_version=None, running_version="0.2.0"
    )

    assert check.status == "warn"
    assert "/opt/broken/bin/linx" in check.message
    assert check.details == {"command_path": "/opt/broken/bin/linx", "command_version": None}
