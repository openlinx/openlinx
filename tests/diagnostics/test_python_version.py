"""Check the Python versions supported by the doctor diagnostic."""

import pytest

from openlinx.diagnostics.python_version import python_check, python_status


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ((3, 11, 9), "fail"),
        ((3, 12, 0), "ok"),
        ((3, 14, 2), "ok"),
        ((3, 15, 0), "fail"),
    ],
)
def test_supported_range(version: tuple[int, int, int], expected: str) -> None:
    assert python_status(version) == expected


@pytest.mark.parametrize(
    ("version_info", "version", "hint"),
    [
        ((3, 15, 0), "3.15.0", "uv tool install --python 3.14 --reinstall openlinx"),
        ((3, 14, 2), "3.14.2", None),
    ],
)
def test_hint_for_an_unsupported_python(
    version_info: tuple[int, int, int], version: str, hint: str | None
) -> None:
    check = python_check(version_info, version=version, executable="/opt/venv/bin/python")

    assert check.hint == hint
