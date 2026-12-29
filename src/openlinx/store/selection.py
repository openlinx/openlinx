"""Resolve the crawl option to a crawl file in the Workspace."""

import os
from collections.abc import Iterable
from dataclasses import replace
from itertools import groupby
from pathlib import Path
from stat import S_ISREG
from typing import Any

from sqlalchemy.exc import DBAPIError, MultipleResultsFound, NoResultFound

from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import (
    CRAWL_FILE_INVALID,
    CRAWL_LOCKED,
    CRAWL_NOT_FOUND,
    CRAWL_NOT_WRITABLE,
    INVALID_VALUE,
    NO_CRAWLS,
)
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.claim import claim_writer
from openlinx.store.connections import requires_rollback
from openlinx.store.identity import check_crawl_id, identify_file
from openlinx.store.ids import CRAWL_FILE_SUFFIX, is_crawl_id, start_second
from openlinx.store.locations import crawl_files
from openlinx.store.reading import invalid_crawl_file, read_metadata, reading
from openlinx.store.records import LATEST, CrawlFile
from openlinx.workspace.discovery import Workspace, managed_mode


def resolve_crawl(
    reference: str, *, workspace: Workspace, cwd: Path, workspace_explicit: bool = False
) -> CrawlFile:
    selected = _resolve(reference, workspace, cwd)
    if workspace_explicit:
        selected = replace(selected, workspace_root=workspace.root)
    return selected


def select_path(path: Path) -> CrawlFile:
    # Checked first: a read-only open of a missing file fails like a broken one.
    if not _is_crawl_file(path):
        raise OpenLinxError(
            CRAWL_NOT_FOUND,
            f"No crawl file exists at {path}.",
            hint=f"Check the path, or leave out --crawl to read the {LATEST} Crawl.",
            details={"file": str(path)},
        )
    # Copied and renamed files are allowed: the row, not the name, says which Crawl it is.
    return replace(_selected(path)[0], by_path=True)


def _resolve(reference: str, workspace: Workspace, cwd: Path) -> CrawlFile:
    if _is_path(reference):
        return select_path(cwd / reference)
    if reference == LATEST:
        return _latest(workspace)
    if is_crawl_id(reference):
        crawl_id = reference
    else:
        raise OpenLinxError(
            INVALID_VALUE,
            f"--crawl {reference} is not {LATEST}, a crawl id or the path of a crawl file.",
            hint=f"Give {LATEST}, an id such as 20260927-140312-k3f9, "
            f"or a path ending in {CRAWL_FILE_SUFFIX}.",
        )
    matches = _matches(workspace, crawl_id)
    if not matches:
        raise OpenLinxError(
            CRAWL_NOT_FOUND,
            f"No Crawl in the Workspace {workspace.root} has the id {crawl_id}.",
            hint=f"Leave out --crawl to read the {LATEST} Crawl, or give the path of a crawl file.",
        )
    return _selected(_candidate(workspace, matches).path, crawl_id)[0]


def _is_path(reference: str) -> bool:
    # os.altsep is None off Windows; a comprehension keeps the set typed str everywhere.
    separators = {s for s in ("/", os.sep, os.altsep) if s}
    return reference.endswith(CRAWL_FILE_SUFFIX) or any(s in reference for s in separators)


def _selected(path: Path, crawl_id: str | None = None) -> tuple[CrawlFile, dict[str, Any]]:
    """Read the Crawl's metadata through the same resolved identity the writer will verify."""
    try:
        identity = identify_file(path)
        metadata = read_metadata(path, identity=identity)
    except OpenLinxError as error:
        # Keep the reader's schema and busy diagnostics. Only identity loss is stage-specific.
        if error.code != CRAWL_NOT_WRITABLE.code:
            raise
        raise invalid_crawl_file(path) from error
    except (OSError, DBAPIError, NoResultFound, MultipleResultsFound) as error:
        raise _unreadable_metadata(path, error) from error
    found_id = metadata["id"]
    if crawl_id is not None:
        check_crawl_id(path, crawl_id, found_id)
    if not isinstance(found_id, str) or not is_crawl_id(found_id):
        raise invalid_crawl_file(path)
    return CrawlFile(id=found_id, path=path, identity=identity), metadata


def _unreadable_metadata(path: Path, error: BaseException) -> OpenLinxError:
    if requires_rollback(error):
        return OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} has a rollback journal that requires recovery.",
            hint="Keep the file and journal together. Recover a verified copy on its own.",
            details={"file": str(path)},
        )
    return invalid_crawl_file(path)


def _is_crawl_file(path: Path) -> bool:
    # Path.is_file can hide permission errors and make an unreadable file look missing.
    try:
        return S_ISREG(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError as error:
        raise invalid_crawl_file(path) from error


def _matches(workspace: Workspace, crawl_id: str | None = None) -> list[CrawlFile]:
    try:
        return list(crawl_files(workspace, crawl_id))
    except OSError as error:
        raise invalid_crawl_file(Path(error.filename or workspace.crawls_dir)) from error


def _candidate(workspace: Workspace, matches: Iterable[CrawlFile]) -> CrawlFile:
    files = iter(matches)
    first = next(files)
    if next(files, None) is not None:
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"More than one crawl file has the id {first.id}.",
            hint="Give the path of the intended file with --crawl.",
            details={"file": str(first.path)},
        )
    # Reject redirects before either metadata or the unpublished-file probe opens SQLite.
    if workspace.is_managed:
        try:
            mode = managed_mode(first.path)
        except OpenLinxError as error:
            raise invalid_crawl_file(first.path) from error
        if not S_ISREG(mode):
            raise invalid_crawl_file(first.path)
    return first


def _latest(workspace: Workspace) -> CrawlFile:
    files = sorted(_matches(workspace), key=lambda file: file.id, reverse=True)
    # Ids order the start seconds. Inside a second, compare the actual start times.
    for _, same_second in groupby(files, key=lambda file: start_second(file.id)):
        candidates = []
        for _, matches in groupby(same_second, key=lambda file: file.id):
            selected = _latest_candidate(_candidate(workspace, matches))
            if selected is not None:
                candidates.append(selected)
        if candidates:
            return max(candidates, key=lambda value: (value[1]["started_at"], value[0].id))[0]
    raise OpenLinxError(
        NO_CRAWLS,
        f"The Workspace {workspace.root} has no Crawl.",
        hint=f"Start one with: {COMMAND_NAME} crawl <url>",
    )


def _latest_candidate(file: CrawlFile) -> tuple[CrawlFile, dict[str, Any]] | None:
    try:
        return _selected(file.path, file.id)
    except OpenLinxError as error:
        if error.code != CRAWL_FILE_INVALID.code or (
            error.__cause__ is not None and requires_rollback(error.__cause__)
        ):
            raise

    # Metadata was unavailable. The creation transaction publishes user_version
    # with the schema, and holds the claim from before the SQLite file exists.
    try:
        with reading(file.path, snapshot=True) as connection:
            unpublished: bool = connection.exec_driver_sql("PRAGMA user_version").scalar_one() == 0
    except DBAPIError as error:
        raise _unreadable_metadata(file.path, error) from error
    if unpublished:
        try:
            with claim_writer(file):
                return _selected(file.path, file.id)
        except OpenLinxError as error:
            if error.code == CRAWL_LOCKED.code:
                return None
            raise
    # Creation may have committed between the metadata read and the version probe.
    return _selected(file.path, file.id)
