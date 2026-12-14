"""Verify that closing a controlling terminal leaves the detached Crawl running."""

import json
import os
import select
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CLI_PROCESS_TIMEOUT
from tests.support.crawl_barriers import await_end, pass_barrier
from tests.support.crawls import query
from tests.support.processes import python_command
from tests.support.workspace import TempWorkspace

_HANGUP = getattr(signal, "SIGHUP", None)
_TERMINAL_OWNER = """
import fcntl
import signal
import subprocess
import sys
import termios

fcntl.ioctl(0, termios.TIOCSCTTY, 0)
signal.signal(signal.SIGHUP, signal.SIG_DFL)
subprocess.run(sys.argv[1:], check=True)
signal.pause()
"""


def _open_terminal() -> tuple[int, int]:
    if sys.platform != "win32":
        return os.openpty()
    else:
        raise RuntimeError("POSIX is required to open a controlling terminal")


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX controlling terminal is required")
def test_hanging_up_the_terminal_does_not_end_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body="<title>Seed</title>", after="/release"),
                "/ready": Page(body="ready", after="/"),
                "/release": Page(body="ready"),
            }
        )
    )
    master, slave = _open_terminal()
    try:
        cli = python_command("-m", "openlinx", "crawl", site.url("/"), "--detach")
        owner = python_command("-c", _TERMINAL_OWNER, *cli.argv)
        try:
            process = subprocess.Popen(
                owner.argv,
                env=owner.env,
                start_new_session=True,
                stdin=slave,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        finally:
            os.close(slave)
        try:
            assert process.stdout is not None
            ready, _, _ = select.select([process.stdout], [], [], CLI_PROCESS_TIMEOUT)
            assert ready, "Detach did not reply from the controlling terminal"
            reply = json.loads(process.stdout.readline())
            assert reply["state"] == "running"
            file = Path(reply["crawl_file"])
            pass_barrier(site, "/ready")
            os.close(master)
            master = -1
            assert _HANGUP is not None
            assert process.wait(timeout=CLI_PROCESS_TIMEOUT) == -_HANGUP
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=CLI_PROCESS_TIMEOUT)
    finally:
        if master != -1:
            os.close(master)
        pass_barrier(site, "/release")

    await_end(file, "completed")
    assert query(file, "SELECT url, status_code FROM urls") == [(site.url("/"), 200)]
