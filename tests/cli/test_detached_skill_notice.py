"""Check the Skill notice on both sides of a real background launch."""

import json
import time
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli_process
from tests.support.workspace import TempWorkspace


@pytest.mark.slow
def test_a_detached_crawls_log_has_no_notice(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    skill = temp_workspace.home / ".agents" / "skills" / "openlinx" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: openlinx\nmetadata: {generator: openlinx, version: 0.0.1}\n---\n",
        encoding="utf-8",
    )
    site = fixture_site(Site({"/": Page(body="<p>Seed</p>")}))

    detached = run_cli_process("crawl", site.url("/"), "--detach")

    assert detached.exit_code == 0, detached.stderr
    assert [entry["code"] for entry in detached.stderr_json_lines()] == ["skill_outdated"]
    log = Path(detached.json()["log_file"])
    deadline = time.monotonic() + CRAWL_PROCESS_TIMEOUT
    while True:
        contents = log.read_text(encoding="utf-8")
        if '"state":"completed"' in contents:
            break
        assert time.monotonic() < deadline, contents
        time.sleep(0.05)
    entries = [json.loads(line) for line in contents.splitlines()]
    notices = [entry for entry in entries if entry.get("code") == "skill_outdated"]
    assert notices == []
    assert entries[0]["event"] == "crawl_started"
