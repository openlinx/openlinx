"""Observe the writer claim opening, protecting and releasing real lock files."""

import errno
import os
import subprocess
import sys
from pathlib import Path

import pytest

from openlinx.file_open import open_file_no_follow
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.claim import claim_writer
from openlinx.store.records import CrawlFile
from tests.support.cli import PROCESS_TIMEOUT, REPO_ROOT
from tests.support.filesystem import before_open, file_symlink
from tests.support.processes import python_command

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

CRAWL_ID = "20260927-140312-k3f9"
_REFUSE_CLAIM = """
import sys
from pathlib import Path

from openlinx.file_open import open_file_no_follow
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.claim import claim_writer
from openlinx.store.records import CrawlFile

try:
    with claim_writer(CrawlFile(sys.argv[1], Path(sys.argv[2]))):
        raise AssertionError("a second writer acquired the claim")
except OpenLinxError as error:
    assert (error.code, error.exit_code) == ("crawl_locked", 5)
    assert error.diagnostic.details == {"file": sys.argv[2]}
"""


@pytest.mark.parametrize("kind", ["symlink", "dangling-symlink", "hard-link"])
def test_claim_refuses_a_link_without_touching_its_target(tmp_path: Path, kind: str) -> None:
    crawl = CrawlFile(CRAWL_ID, tmp_path / f"{CRAWL_ID}.sqlite")
    lock_path = crawl.path.with_suffix(".lock")
    other = tmp_path / "unrelated"
    if kind != "dangling-symlink":
        other.write_bytes(b"untouched")
    if kind == "hard-link":
        os.link(other, lock_path)
    else:
        file_symlink(lock_path, other.name)

    with pytest.raises(OpenLinxError) as caught, claim_writer(crawl):
        pass

    assert (caught.value.code, caught.value.exit_code, caught.value.diagnostic.details) == (
        "crawl_not_writable",
        7,
        {"file": str(crawl.path)},
    )
    if kind == "dangling-symlink":
        assert lock_path.is_symlink()
        assert not other.exists()
    else:
        assert other.read_bytes() == b"untouched"
        assert lock_path.samefile(other)
    assert not crawl.path.exists()


@pytest.mark.parametrize("existing", [False, True], ids=["create", "reopen"])
def test_claim_open_race_leaves_a_link_target_absent(tmp_path: Path, existing: bool) -> None:
    crawl = CrawlFile(CRAWL_ID, tmp_path / f"{CRAWL_ID}.sqlite")
    lock_path = crawl.path.with_suffix(".lock")
    displaced = lock_path.with_name("displaced")
    target = tmp_path / "unrelated"
    if existing:
        lock_path.write_bytes(b"untouched")

    def swap() -> None:
        if existing:
            lock_path.rename(displaced)
        file_symlink(lock_path, target.name)

    with before_open(lock_path, swap), pytest.raises(OpenLinxError) as caught, claim_writer(crawl):
        pass

    assert (caught.value.code, caught.value.exit_code) == ("crawl_not_writable", 7)
    assert lock_path.is_symlink()
    assert not target.exists()
    if existing:
        assert displaced.read_bytes() == b"untouched"


def test_reopen_refuses_a_link_to_an_existing_file_at_the_open_boundary(tmp_path: Path) -> None:
    target = tmp_path / "unrelated"
    target.write_bytes(b"untouched")
    # Prove the existing target is openable before checking the link itself.
    os.close(open_file_no_follow(target, os.O_RDWR))
    link = tmp_path / "claim"
    file_symlink(link, target.name)

    expected_errno = errno.EINVAL if sys.platform == "win32" else errno.ELOOP
    with pytest.raises(OSError, check=lambda error: error.errno == expected_errno):
        os.close(open_file_no_follow(link, os.O_RDWR))

    assert link.is_symlink()
    assert target.read_bytes() == b"untouched"


def test_claim_still_excludes_another_process_and_reuses_the_lock(tmp_path: Path) -> None:
    crawl = CrawlFile(CRAWL_ID, tmp_path / f"{CRAWL_ID}.sqlite")
    lock_path = crawl.path.with_suffix(".lock")
    command = python_command("-c", _REFUSE_CLAIM, crawl.id, str(crawl.path))

    with claim_writer(crawl) as path:
        assert path == crawl.path.resolve()
        assert lock_path.is_file()
        held = lock_path.stat()
        attempted = subprocess.run(
            command.argv,
            cwd=REPO_ROOT,
            env=command.env,
            capture_output=True,
            text=True,
            timeout=PROCESS_TIMEOUT,
            check=False,
        )
        assert attempted.returncode == 0, attempted.stderr

    with claim_writer(crawl):
        assert os.path.samestat(held, lock_path.stat())
    with pytest.raises(FileExistsError), claim_writer(crawl, exclusive=True):
        pass
    assert lock_path.read_bytes() == b""


if sys.platform != "win32":

    @pytest.mark.timeout(6)
    def test_claim_refuses_a_named_pipe(tmp_path: Path) -> None:
        crawl = CrawlFile(CRAWL_ID, tmp_path / f"{CRAWL_ID}.sqlite")
        lock_path = crawl.path.with_suffix(".lock")
        os.mkfifo(lock_path)
        opened: list[int] = []
        observing = True

        def audit(event: str, args: tuple[object, ...]) -> None:
            if observing and event == "open" and args[0] == str(lock_path):
                flags = args[2]
                assert isinstance(flags, int)
                opened.append(flags)

        sys.addaudithook(audit)
        try:
            with pytest.raises(OpenLinxError) as caught, claim_writer(crawl):
                pass
        finally:
            observing = False

        # An exclusive create would also be safe, but an ordinary open can block.
        assert all(flags & os.O_CREAT and flags & os.O_EXCL for flags in opened)

        assert (caught.value.code, caught.value.exit_code, caught.value.diagnostic.details) == (
            "crawl_not_writable",
            7,
            {"file": str(crawl.path)},
        )

    def test_claim_does_not_yield_when_its_locked_file_no_longer_matches_the_path(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        crawl = CrawlFile(CRAWL_ID, tmp_path / f"{CRAWL_ID}.sqlite")
        lock_path = crawl.path.with_suffix(".lock")
        lock_path.write_bytes(b"initial")
        displaced = lock_path.with_name("displaced")
        real_flock = fcntl.flock

        def flock(fd: int, flags: int) -> None:
            real_flock(fd, flags)
            if flags == fcntl.LOCK_EX | fcntl.LOCK_NB:
                lock_path.rename(displaced)
                lock_path.write_bytes(b"replacement")

        monkeypatch.setattr(fcntl, "flock", flock)
        with pytest.raises(OpenLinxError) as caught, claim_writer(crawl):
            pass

        assert (caught.value.code, caught.value.exit_code) == ("crawl_not_writable", 7)
        assert (displaced.read_bytes(), lock_path.read_bytes()) == (b"initial", b"replacement")


if sys.platform == "win32":

    def test_claim_closes_its_handle_when_descriptor_conversion_fails(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        crawl = CrawlFile(CRAWL_ID, tmp_path / f"{CRAWL_ID}.sqlite")
        lock_path = crawl.path.with_suffix(".lock")

        def fail_conversion(handle: int, flags: int) -> int:
            raise OSError(errno.EMFILE, "No descriptor available")

        with monkeypatch.context() as system:
            system.setattr(msvcrt, "open_osfhandle", fail_conversion)
            with pytest.raises(OpenLinxError) as caught, claim_writer(crawl):
                pass

        assert (caught.value.code, caught.value.exit_code) == ("crawl_not_writable", 7)
        assert lock_path.is_file()
        # Windows refuses deletion while a handle that did not share delete remains open.
        lock_path.unlink()
