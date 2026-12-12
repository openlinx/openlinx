"""Leave a genuine SQLite rollback journal through process death."""

import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

from tests.support.cli import PROCESS_TIMEOUT
from tests.support.processes import python_command

_LEAVE_HOT_JOURNAL = """
import os
import sqlite3
import sys
from pathlib import Path

from openlinx.store.claim import claim_writer
from openlinx.store.records import CrawlFile

selected = CrawlFile(sys.argv[2], Path(sys.argv[1]))
with claim_writer(selected):
    db = sqlite3.connect(selected.path)
    db.execute("PRAGMA cache_size = 3")
    db.execute("BEGIN IMMEDIATE")
    if sys.argv[3]:
        db.execute("UPDATE crawl SET id = ?", (sys.argv[3],))
    db.execute("DELETE FROM seeds")
    db.execute(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 118)"
        " INSERT INTO seeds SELECT i, 'uncommitted-' || hex(zeroblob(1024)) FROM n"
    )
    os._exit(23)
"""


def leave_hot_journal(path: Path, crawl_id: str, *, uncommitted_id: str = "") -> Path:
    """Crash after dirty pages spill and verify SQLite requires a rollback."""
    command = python_command("-c", _LEAVE_HOT_JOURNAL, str(path), crawl_id, uncommitted_id)
    owner = subprocess.run(
        command.argv, env=command.env, capture_output=True, timeout=PROCESS_TIMEOUT, check=False
    )
    assert owner.returncode == 23, owner.stderr
    journal = path.with_name(path.name + "-journal")
    assert journal.read_bytes().startswith(bytes.fromhex("d9d505f920a163d7"))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
        with pytest.raises(sqlite3.OperationalError) as error:
            reader.execute("SELECT id FROM crawl").fetchone()
        assert error.value.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK
    return journal
