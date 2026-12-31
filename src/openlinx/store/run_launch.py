"""Reserve a Crawl log and observe the committed admission of a background process."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import bindparam, select
from sqlalchemy.exc import DBAPIError

from openlinx.file_open import create_file_no_follow
from openlinx.output.codes import CRAWL_NOT_WRITABLE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.identity import check_crawl_id
from openlinx.store.ids import Choice, crawl_log_path, crawl_path, new_crawl_id
from openlinx.store.locations import has_crawl, reserve_id
from openlinx.store.reading import reading
from openlinx.store.records import CrawlFile, NewCrawl
from openlinx.store.schema import crawl, crawl_runs
from openlinx.workspace.creation import as_workspace_not_writable, create_data_folder
from openlinx.workspace.discovery import workspace_for_seed

_ADMITTED = (
    select(crawl_runs.c.id, crawl_runs.c.pid)
    .where(
        crawl_runs.c.pid == bindparam("owner_pid"),
        crawl_runs.c.id > bindparam("previous_run"),
        crawl_runs.c.detached == 1,
    )
    .order_by(crawl_runs.c.id)
    .limit(1)
)


@contextmanager
def reserve_crawl_log(
    request: NewCrawl, at: datetime, choice: Choice
) -> Iterator[tuple[CrawlFile, Path, BinaryIO]]:
    workspace = workspace_for_seed(request.workspace, request.first_input)
    label = request.file_label
    create_data_folder(workspace)
    while True:
        crawl_id = new_crawl_id(at, choice)
        file = crawl_path(workspace.crawls_dir, crawl_id, label)
        log = crawl_log_path(file, crawl_id)
        claim = file.with_name(f"{crawl_id}.lock")
        with ExitStack() as opened:
            with as_workspace_not_writable(workspace):
                if not reserve_id(workspace, crawl_id):
                    continue
                try:
                    stream = opened.enter_context(
                        create_file_no_follow(log, managed_root=workspace.managed_root)
                    )
                except FileExistsError:
                    continue
                if claim.exists() or has_crawl(workspace, crawl_id):
                    opened.close()
                    log.unlink()
                    continue
            yield CrawlFile(id=crawl_id, path=file), log, stream
        return


def read_admitted_run(
    selected: CrawlFile, *, pid: int, previous_run: int
) -> tuple[int, int] | None:
    """Match the spawned child in a short snapshot, propagating an unavailable read."""
    if not selected.path.is_file():
        return None
    try:
        with reading(
            selected.path, identity=selected.identity, snapshot=True, busy_seconds=0
        ) as connection:
            if connection.exec_driver_sql("PRAGMA user_version").scalar_one() == 0:
                return None
            check_crawl_id(
                selected.path, selected.id, connection.execute(select(crawl.c.id)).scalar_one()
            )
            row = connection.execute(
                _ADMITTED, {"owner_pid": pid, "previous_run": previous_run}
            ).one_or_none()
            return None if row is None else (row.id, row.pid)
    except OpenLinxError as error:
        if error.code == CRAWL_NOT_WRITABLE.code and not selected.path.exists():
            return None
        raise
    except DBAPIError:
        if not selected.path.exists():
            return None
        raise
