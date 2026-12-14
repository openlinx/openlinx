"""Verify that the Crawl CLI benchmark reserves its output before starting work."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Never

import pytest

from scripts.crawl_pool_cli import main
from tests.support.filesystem import before_open, file_symlink

_REPORTS = ("init.json", "cli.json", "cli-events.jsonl")
_SAVED = b"previous measurement\r\n"


def _no_process(*args: object, **kwargs: object) -> Never:
    raise FileNotFoundError("test stopped at process creation")


@pytest.fixture
def result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = (tmp_path / "result").resolve()
    folder.mkdir()
    monkeypatch.setattr(sys, "argv", ["crawl_pool_cli", "--result", str(folder), "--pages", "1"])
    monkeypatch.setattr(subprocess, "Popen", _no_process)
    return folder


@pytest.mark.parametrize("name", _REPORTS)
@pytest.mark.parametrize("kind", ["file", "symlink", "dangling-symlink"])
def test_an_existing_report_is_preserved_before_any_other_output(
    result: Path, capsys: pytest.CaptureFixture[str], name: str, kind: str
) -> None:
    report = result / name
    target = result.parent / "saved.txt"
    if kind == "file":
        report.write_bytes(_SAVED)
    else:
        if kind == "symlink":
            target.write_bytes(_SAVED)
        file_symlink(report, str(target))

    with pytest.raises((SystemExit, FileNotFoundError)) as refused:
        main()

    if kind == "dangling-symlink":
        assert not target.exists()
    else:
        assert report.read_bytes() == _SAVED
    assert report.is_symlink() == (kind != "file")
    assert {path.name for path in result.iterdir()} == {name}
    assert isinstance(refused.value, SystemExit)
    assert refused.value.code == 2
    assert f"already exists: {report}" in capsys.readouterr().err


@pytest.mark.parametrize("name", _REPORTS)
@pytest.mark.parametrize("target_exists", [True, False], ids=["existing-target", "dangling"])
def test_a_symlink_created_just_before_open_leaves_its_target_untouched(
    result: Path, capsys: pytest.CaptureFixture[str], name: str, target_exists: bool
) -> None:
    report = result / name
    target = result.parent / "saved.txt"
    if target_exists:
        target.write_bytes(_SAVED)

    with (
        before_open(report, lambda: file_symlink(report, str(target))),
        pytest.raises((SystemExit, FileNotFoundError)) as refused,
    ):
        main()

    assert report.is_symlink()
    if target_exists:
        assert target.read_bytes() == _SAVED
    else:
        assert not target.exists()
    assert not (result / "workspace").exists()
    assert isinstance(refused.value, SystemExit)
    assert refused.value.code == 2
    assert f"already exists: {report}" in capsys.readouterr().err


def test_a_fresh_result_reserves_all_reports_before_process_creation(result: Path) -> None:
    with pytest.raises(FileNotFoundError, match="test stopped at process creation"):
        main()

    assert {path.name: path.read_bytes() for path in result.iterdir()} == {
        "init.json": b"",
        "cli.json": b"",
        "cli-events.jsonl": b"",
    }


if sys.platform != "win32":

    def test_each_report_creation_reaches_the_os_with_no_follow_and_the_right_access(
        result: Path,
    ) -> None:
        paths = {str(result / name): name for name in _REPORTS}
        exclusive_no_follow = os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        mask = exclusive_no_follow | os.O_ACCMODE
        flags_by_name: dict[str, int] = {}
        observing = True

        def capture(event: str, args: tuple[object, ...]) -> None:
            if observing and event == "open":
                path, _, flags = args
                if isinstance(path, str) and path in paths and isinstance(flags, int):
                    flags_by_name[paths[path]] = flags & mask

        sys.addaudithook(capture)
        try:
            with pytest.raises(FileNotFoundError, match="test stopped at process creation"):
                main()
        finally:
            observing = False

        assert flags_by_name == {
            "init.json": exclusive_no_follow | os.O_WRONLY,
            "cli.json": exclusive_no_follow | os.O_RDWR,
            "cli-events.jsonl": exclusive_no_follow | os.O_WRONLY,
        }
