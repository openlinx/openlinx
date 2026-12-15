"""Measure Crawl writer throughput by hand against the declared schema."""

import argparse
import contextlib
import hashlib
import json
import math
import multiprocessing
import os
import platform
import sqlite3
import sys
import tempfile
import threading
import time
from array import array
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from itertools import batched
from multiprocessing.synchronize import Event
from pathlib import Path
from typing import Any, NamedTuple

import psutil
from sqlalchemy import (
    Connection,
    bindparam,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from openlinx.clock import SystemClock
from openlinx.crawl.scope import scope_rules
from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.codes import CRAWL_BUSY
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.services.crawls import create_crawl
from openlinx.store.reading import reading
from openlinx.store.records import NewCrawl, SecretNames
from openlinx.store.schema import links as declared_links
from openlinx.store.schema import origins, urls
from openlinx.store.writer import CrawlWriter, CrawlWriterClosedError
from openlinx.workspace.discovery import resolve_workspace

# A run by path needs the repository root to resolve the same package as a run by module.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.writer_link_layouts import LAYOUTS, LinkWriter, install_layout

PAGES = 20_000
RATE_WINDOW_PAGES = 5_000
POISON_EVERY = 997
HOST = "https://www.site.test"
EXTERNALS = 5_000
# Repeated navigation, header and footer Links model a shared template plus each Page's own
# Links: 466 rows to 367 targets per Page.
TEMPLATES = 4
TEMPLATE_TARGETS = 250
TEMPLATE_REPEATS = 80
INTERNAL_TARGETS = 104
EXTERNAL_TARGETS = 13
OWN_REPEATS = 19
# A prime, so a Page's internal targets are distinct when the Page count is above
# INTERNAL_TARGETS and is not a multiple of INTERNAL_STRIDE.
INTERNAL_STRIDE = 191
LINK_ROWS_PER_PAGE = (
    TEMPLATE_TARGETS + TEMPLATE_REPEATS + INTERNAL_TARGETS + EXTERNAL_TARGETS + OWN_REPEATS
)
ANCHORS = tuple(f"Read about topic {n}" for n in range(50))

# The measured 20,000-Page run on the declared layout passes these limits (docs/benchmarks.md).
MIN_PAGES_PER_S = 12.0
MIB = 2**20
MAX_WAL_MIB = 300
MAX_RSS_MIB = 400
SAMPLE_SECONDS = 0.2
READ_PAUSE_SECONDS = 1.0

UPSERT_URLS = sqlite_insert(urls).on_conflict_do_nothing(index_elements=["url"])
INSERT_URLS = insert(urls)
READ_IDS = select(urls.c.url, urls.c.id).where(urls.c.url.in_(bindparam("urls", expanding=True)))
UPDATE_URL = update(urls).where(urls.c.id == bindparam("page_id"))
INSERT_LINKS = insert(declared_links)
INLINKS = (
    "SELECT source_url_id, anchor_text FROM links WHERE target_url_id = :target"
    " AND type = 'hyperlink' ORDER BY source_url_id, ordinal LIMIT 50"
)

READS = (
    INLINKS,
    "SELECT fetch_state, count(*) FROM urls GROUP BY fetch_state",
    "SELECT target_url_id, count(*) AS n FROM links GROUP BY target_url_id"
    " ORDER BY n DESC LIMIT 20",
    "SELECT ordinal, target_url_id, type FROM links WHERE source_url_id = :source ORDER BY ordinal",
)


class Link(NamedTuple):
    # Its index in Site.urls.
    target: int
    type: str
    element: str
    attribute: str
    anchor_text: str | None
    link_position: str


@dataclass(frozen=True)
class Site:
    urls: list[str]
    # Each origin of the URLs; a URL's origin_id is its index + 1.
    origins: list[str]
    discovered: list[dict[str, Any]]
    templates: list[list[Link]]
    fetched: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Page:
    url_id: int
    template: int
    # Indexes in Site.urls of the Page's own Link targets, repeats included, in Link order.
    targets: array[int]
    poisoned: bool


def build_site(page_count: int, *, layout_trial: bool = False) -> Site:
    page_urls = [
        f"{HOST}/{('news', 'shop', 'docs', 'blog')[n % 4]}/page-{n}" for n in range(page_count)
    ]
    template_urls = [
        f"{HOST}/t{t}/nav-{j}" for t in range(TEMPLATES) for j in range(TEMPLATE_TARGETS)
    ]
    external_urls = [f"https://ext{k % 50}.example/r/{k}" for k in range(EXTERNALS)]
    urls = page_urls + template_urls + external_urls
    origins = list(dict.fromkeys(_origin(url) for url in urls))
    origin_ids = {origin: index + 1 for index, origin in enumerate(origins)}
    templates: list[list[Link]] = []
    via = ["hyperlink"] * len(urls)
    for t in range(TEMPLATES):
        links: list[Link] = []
        for j in range(TEMPLATE_TARGETS):
            target = page_count + t * TEMPLATE_TARGETS + j
            if j < 10:
                link = Link(target, "css", "link", "href", None, "head")
            elif j < 30:
                link = Link(target, "image", "img", "src", None, "header")
            else:
                link = Link(target, "hyperlink", "a", "href", f"Section {j}", "navigation")
            via[target] = link.type
            links.append(link)
        # The footer repeats part of the navigation.
        footer = links[30 : 30 + TEMPLATE_REPEATS]
        links += (
            [link._replace(link_position="footer") for link in footer] if layout_trial else footer
        )
        templates.append(links)
    # All synthetic URLs of an origin and discovery type share these values.
    discovery_kinds = dict.fromkeys(via)
    discovery_defaults = {
        (origin, kind): {
            "host": origin.split("/")[2],
            "origin_id": origin_ids[origin],
            "is_internal": origin == HOST,
            "in_scope": origin == HOST,
            "crawl_depth": 2,
            "discovered_via": kind,
            "fetch_state": "queued",
            "skip_reason": None,
            "parsed": False,
        }
        for origin in origins
        for kind in discovery_kinds
    }
    discovered = [
        discovery_defaults[(_origin(url), kind)] for url, kind in zip(urls, via, strict=True)
    ]
    fetched = {
        "fetch_state": "fetched",
        "status_code": 200,
        "content_type": "text/html; charset=utf-8",
        "response_time_ms": 240,
        "fetched_at": datetime.now(UTC),
        "parsed": True,
    }
    return Site(urls, origins, discovered, templates, fetched)


def _origin(url: str) -> str:
    scheme, _, host = url.split("/")[:3]
    return f"{scheme}//{host}"


def prepare_pages(page_count: int) -> list[Page]:
    externals_start = page_count + TEMPLATES * TEMPLATE_TARGETS
    typecode = "H" if externals_start + EXTERNALS <= 2**16 else "l"
    prepared = []
    for n in range(page_count):
        internal = [(n + 1 + k * INTERNAL_STRIDE) % page_count for k in range(INTERNAL_TARGETS)]
        external = [externals_start + (n * 13 + k) % EXTERNALS for k in range(EXTERNAL_TARGETS)]
        targets = array(typecode, internal + external + internal[:OWN_REPEATS])
        prepared.append(Page(n + 1, n % TEMPLATES, targets, (n + 1) % POISON_EVERY == 0))
    return prepared


def write_page(
    site: Site, page: Page, layout_writer: LinkWriter | None, connection: Connection
) -> None:
    links = site.templates[page.template] + [
        Link(target, "hyperlink", "a", "href", ANCHORS[(page.url_id + n) % len(ANCHORS)], "content")
        for n, target in enumerate(page.targets)
    ]
    targets = list(dict.fromkeys(link.target for link in links))
    connection.execute(
        UPSERT_URLS,
        [
            {**site.discovered[target], "url": site.urls[target], "found_on_url_id": page.url_id}
            for target in targets
        ],
    )
    target_column = "target"
    target_values: dict[str, int] | None = None
    if layout_writer is None:
        # Keep the capacity check's original workload for comparison with the historical run.
        read_back = connection.execute(
            READ_IDS, {"urls": [site.urls[target] for target in targets]}
        )
        target_values = dict(read_back.all())
        target_column = "target_url_id"
    connection.execute(UPDATE_URL, {"page_id": page.url_id, **site.fetched})
    rows = [
        {
            "source_url_id": page.url_id,
            "ordinal": ordinal,
            target_column: site.urls[target]
            if target_values is None
            else target_values[site.urls[target]],
            "type": kind,
            "declared_in": "head" if position == "head" else "body",
            "element": element,
            "attribute": attribute,
            "anchor_text": anchor,
            "alt_text": f"Illustration for section {ordinal - 1}"
            if layout_writer is not None and kind == "image"
            else None,
            "rel": None,
            "rel_nofollow": False,
            "rel_ugc": False,
            "rel_sponsored": False,
            "followed": True,
            "hreflang": None,
            "media": None,
            "link_position": position,
            "html_source": None,
        }
        for ordinal, (target, kind, element, attribute, anchor, position) in enumerate(
            links, start=1
        )
    ]
    if layout_writer is not None:
        # Contextual Links include some changing text and a mix of rel/follow values.
        for offset, row in enumerate(rows[-len(page.targets) :]):
            if offset % 17 == 0:
                row["anchor_text"] = f"Read more about Page {page.url_id}, item {offset}"
            if offset % 23 == 0:
                row.update(rel="nofollow ugc", rel_nofollow=True, rel_ugc=True, followed=False)
    if layout_writer is None:
        layout_writer = write_declared_links
    layout_writer(connection, rows)
    if page.poisoned:
        layout_writer(connection, rows[:1])


def write_declared_links(connection: Connection, rows: list[dict[str, Any]]) -> None:
    connection.execute(INSERT_LINKS, rows)


def seed_pages(site: Site, page_count: int, connection: Connection) -> None:
    connection.execute(
        insert(origins),
        [
            {
                "id": index + 1,
                "origin": origin,
                "host": origin.split("/")[2],
                "is_internal": origin == HOST,
            }
            for index, origin in enumerate(site.origins)
        ],
    )
    # A single transaction seeds the Pages, with a bounded list of SQL parameters.
    for batch in batched(range(page_count), 1000):
        connection.execute(
            INSERT_URLS,
            [
                {
                    **site.discovered[n],
                    "id": n + 1,
                    "url": site.urls[n],
                    "crawl_depth": 1,
                    "found_on_url_id": None,
                }
                for n in batch
            ],
        )


def read_while_written(
    path: Path, page_count: int, ready: Event, stop: Event, result: Path, layout: str | None
) -> None:
    reads = busy = rounds = 0
    inlink_ms = []
    while not stop.is_set():
        params = {
            # Cycle through hot navigation targets and ordinary targets in the first
            # template. Both are present from the first committed Page.
            "target": page_count + 31 + rounds % (TEMPLATE_TARGETS - 30),
            "source": 1 + rounds * 7_919 % page_count,
        }
        for sql in READS if layout is None else (INLINKS,):
            try:
                started = time.perf_counter()
                with reading(path) as connection:
                    rows = connection.execute(text(sql), params).all()
                if sql == INLINKS and rows and not stop.is_set():
                    inlink_ms.append(1000 * (time.perf_counter() - started))
                reads += 1
            except OpenLinxError as error:
                if error.code != CRAWL_BUSY.code:
                    raise
                busy += 1
        rounds += 1
        ready.set()
        stop.wait(READ_PAUSE_SECONDS)
    inlink_ms.sort()
    result.write_text(
        json.dumps(
            {
                "reads": reads,
                "busy": busy,
                "inlink_samples": len(inlink_ms),
                "inlink_p95_ms": inlink_ms[math.ceil(0.95 * len(inlink_ms)) - 1]
                if inlink_ms
                else None,
            }
        ),
        encoding="utf-8",
    )


class Peaks:
    def __init__(self, wal: Path) -> None:
        self.wal_bytes = 0
        self.rss_bytes = 0
        self._wal = wal
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample)

    def __enter__(self) -> "Peaks":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def _sample(self) -> None:
        process = psutil.Process()
        while True:
            # Sample once after stop is requested, while the Writer still holds the WAL.
            stopping = self._stop.is_set()
            self.rss_bytes = max(self.rss_bytes, process.memory_info().rss)
            with contextlib.suppress(FileNotFoundError):
                self.wal_bytes = max(self.wal_bytes, self._wal.stat().st_size)
            if stopping:
                return
            self._stop.wait(SAMPLE_SECONDS)


def check_atomicity(
    path: Path, pages: list[Page], failed: dict[int, str], layout: str | None
) -> dict[str, Any]:
    poisoned = [page.url_id for page in pages if page.poisoned]
    with reading(path) as connection:
        rows_left: int = connection.execute(
            select(
                select(func.count())
                .select_from(declared_links)
                .where(declared_links.c.source_url_id.in_(poisoned))
                .scalar_subquery()
                + select(func.count()).where(urls.c.found_on_url_id.in_(poisoned)).scalar_subquery()
                + select(func.count())
                .where(urls.c.id.in_(poisoned), urls.c.fetch_state != "queued")
                .scalar_subquery()
            )
        ).scalar_one()
        pages_stored = connection.execute(
            select(func.count()).where(urls.c.fetch_state == "fetched")
        ).scalar_one()
        link_rows = connection.execute(
            select(func.count()).select_from(declared_links)
        ).scalar_one()
        integrity: list[str] = list(connection.exec_driver_sql("PRAGMA integrity_check").scalars())
        foreign_key_violations = len(connection.exec_driver_sql("PRAGMA foreign_key_check").all())
        stored_link = tuple(
            connection.exec_driver_sql(
                "SELECT urls.url, links.anchor_text, links.link_position FROM links"
                " JOIN urls ON urls.id = links.target_url_id"
                " WHERE links.source_url_id = 1 AND links.ordinal = 31"
            ).one()
        )
        orphan_attributes = (
            connection.exec_driver_sql(
                "SELECT count(*) FROM link_attributes WHERE key NOT IN"
                " (SELECT DISTINCT attribute_key FROM link_edges)"
            ).scalar_one()
            if layout == "D"
            else 0
        )
        payload_sha256 = None
        if len(pages) < POISON_EVERY:
            digest = hashlib.sha256()
            stable_rows = select(declared_links).order_by(
                declared_links.c.source_url_id, declared_links.c.ordinal
            )
            for row in connection.execute(stable_rows):
                digest.update(json.dumps(tuple(row), separators=(",", ":")).encode())
                digest.update(b"\n")
            payload_sha256 = digest.hexdigest()
    expected_pages = len(pages) - len(poisoned)
    return {
        "ok": failed == dict.fromkeys(poisoned, "SQLITE_CONSTRAINT_PRIMARYKEY")
        and rows_left == 0
        and pages_stored == expected_pages
        and link_rows == expected_pages * LINK_ROWS_PER_PAGE
        and integrity == ["ok"]
        and foreign_key_violations == 0
        and orphan_attributes == 0
        and stored_link == (f"{HOST}/t0/nav-30", "Section 30", "navigation"),
        "failed_units": len(failed),
        "poisoned_units": len(poisoned),
        "rows_left_by_failed_units": rows_left,
        "pages_stored": pages_stored,
        "link_rows": link_rows,
        "integrity_check": "; ".join(integrity),
        "foreign_key_violations": foreign_key_violations,
        "orphan_attributes": orphan_attributes,
        "error_kinds": sorted(set(failed.values())),
        "payload_sha256": payload_sha256,
    }


def window_rates(started: float, resolved_at: list[float]) -> list[float]:
    rates = []
    previous = started
    for start in range(0, len(resolved_at) - RATE_WINDOW_PAGES + 1, RATE_WINDOW_PAGES):
        ended = max(resolved_at[start : start + RATE_WINDOW_PAGES])
        rates.append(round(RATE_WINDOW_PAGES / (ended - previous), 1))
        previous = ended
    return rates


def machine() -> dict[str, Any]:
    return {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpus": os.cpu_count(),
        "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
    }


def measure_disk(path: Path, layout: str | None) -> dict[str, Any]:
    with reading(path) as connection:
        page_size: int = connection.exec_driver_sql("PRAGMA page_size").scalar_one()
        journal: str = connection.exec_driver_sql("PRAGMA journal_mode").scalar_one()
        table, kind, without_rowid = connection.exec_driver_sql(
            "SELECT name, type, wr FROM pragma_table_list WHERE name = ? AND schema = 'main'",
            ("link_edges" if layout == "D" else "links",),
        ).one()
        indexes: dict[str, list[str]] = {}
        for name, column in connection.exec_driver_sql(
            "SELECT idx.name, col.name"
            " FROM pragma_index_list(?) AS idx JOIN pragma_index_info(idx.name) AS col"
            " WHERE idx.origin = 'c' ORDER BY idx.name, col.seqno",
            (table,),
        ):
            indexes.setdefault(name, []).append(column)
        link_bytes = (
            connection.exec_driver_sql(
                "SELECT coalesce(sum(pgsize), 0) FROM dbstat"
                " WHERE name LIKE 'links%' OR name LIKE 'sqlite_autoindex_links_%'"
                " OR name IN ('link_edges', 'link_attributes')"
            ).scalar_one()
            if layout
            else None
        )
    stat = path.stat()
    return {
        "page_size": page_size,
        "journal": journal,
        "database_bytes": stat.st_size,
        "allocated_bytes": getattr(stat, "st_blocks", 0) * 512 or None,
        "link_bytes": link_bytes,
        "link_storage": kind if kind == "view" else "without_rowid" if without_rowid else "rowid",
        "link_indexes": indexes,
    }


def set_sqlite_page_size(path: Path, page_size: int) -> None:
    # SQLite cannot change the page size of a WAL database. Rebuild the fresh, empty
    # scratch schema in rollback mode, then restore WAL before timing any writes.
    with contextlib.closing(sqlite3.connect(path, autocommit=True)) as connection:
        if connection.execute("PRAGMA journal_mode").fetchone() != ("wal",):
            raise RuntimeError("the SQLite page-size experiment requires WAL mode")
        if connection.execute("PRAGMA journal_mode = DELETE").fetchone() != ("delete",):
            raise RuntimeError("cannot switch the scratch Crawl to rollback mode")
        connection.execute(f"PRAGMA page_size = {page_size}")
        connection.execute("VACUUM")
        if connection.execute("PRAGMA page_size").fetchone() != (page_size,):
            raise RuntimeError("SQLite refused the requested page size")
        if connection.execute("PRAGMA journal_mode = WAL").fetchone() != ("wal",):
            raise RuntimeError("cannot restore WAL on the scratch Crawl")


def measure(
    folder: Path,
    page_count: int,
    layout: str | None = None,
    *,
    sqlite_page_size: int | None = None,
    concurrent_reader: bool = True,
) -> dict[str, Any]:
    workspace = resolve_workspace(cwd=folder, flag=folder, home=folder)
    with create_crawl(
        NewCrawl(
            workspace=workspace,
            crawl_mode="links",
            seeds=[f"{HOST}/"],
            command_argv=["linx", "crawl", f"{HOST}/"],
            cwd=folder,
            config={},
            scope=scope_rules(NormalizedUrl(f"{HOST}/")).to_json(),
            secret_names=SecretNames(),
            journal_setting="auto",
            rules=(),
            section_crawl=False,
        ),
        SystemClock(),
        Collected(),
    ) as crawl:
        if sqlite_page_size is not None:
            set_sqlite_page_size(crawl.path, sqlite_page_size)
        elif not concurrent_reader:
            with reading(crawl.path) as connection:
                journal: str = connection.exec_driver_sql("PRAGMA journal_mode").scalar_one()
            if journal != "wal":
                raise RuntimeError(f"the SQLite experiment requires WAL mode, got {journal}")
        layout_writer = install_layout(crawl.path, layout) if layout else None
        site = build_site(page_count, layout_trial=layout is not None)
        pages = prepare_pages(page_count)
        resolved_at = [0.0] * page_count
        failed: dict[int, str] = {}

        def resolved(page: Page, future: Future[None]) -> None:
            resolved_at[page.url_id - 1] = time.perf_counter()
            error = future.exception()
            if isinstance(error, IntegrityError) and isinstance(error.orig, sqlite3.Error):
                failed[page.url_id] = error.orig.sqlite_errorname
            elif error is not None:
                failed[page.url_id] = type(error).__name__

        spawn = multiprocessing.get_context("spawn")
        ready = spawn.Event()
        stop = spawn.Event()
        reader_result = folder / "reader.json"
        reader = (
            spawn.Process(
                target=read_while_written,
                args=(crawl.path, page_count, ready, stop, reader_result, layout),
            )
            if concurrent_reader
            else None
        )
        wal = crawl.path.with_name(crawl.path.name + "-wal")
        try:
            with CrawlWriter(crawl.path, SystemClock()) as writer:
                writer.run(partial(seed_pages, site, page_count))
                writer.flush()
                if reader is not None:
                    reader.start()
                    if not ready.wait(timeout=30):
                        raise RuntimeError("the reader did not complete its first round")
                with Peaks(wal) as peaks:
                    started = time.perf_counter()
                    for page in pages:
                        future: Future[None] = writer.submit(
                            partial(write_page, site, page, layout_writer)
                        )
                        future.add_done_callback(partial(resolved, page))
                    writer.flush()
                    elapsed = time.perf_counter() - started
                    stop.set()
        # A writer that ends is a failure the check exists to report: a later call raises that the
        # writer is closed, and a flush raises the failure itself.
        except Exception as error:
            cause = error.__cause__ if isinstance(error, CrawlWriterClosedError) else error
            failure = f"{type(cause).__name__}: {cause}"
            return {
                "machine": machine(),
                "pages": page_count,
                "run_failed": failure,
                "below_floor": [f"the run failed: {failure}"],
            }
        finally:
            stop.set()
            if reader is not None and reader.pid is not None:
                reader.join()
        wal_after_close = 0
        with contextlib.suppress(FileNotFoundError):
            wal_after_close = wal.stat().st_size
        atomicity = check_atomicity(crawl.path, pages, failed, layout)
        reader_counts = (
            json.loads(reader_result.read_text(encoding="utf-8")) if reader_result.exists() else {}
        )
        reader_ok = reader is None or (
            reader.exitcode == 0
            and reader_counts.get("inlink_samples" if page_count == PAGES else "reads", 0) > 0
        )
        disk = measure_disk(crawl.path, layout)
        failures = below_floor(
            page_count / elapsed,
            peaks,
            reader_ok,
            atomicity["ok"],
            check_capacity=layout is None and concurrent_reader and sqlite_page_size is None,
        )
        if not concurrent_reader or sqlite_page_size is not None:
            if disk["journal"] != "wal":
                failures.append(f"the SQLite experiment requires WAL mode, got {disk['journal']}")
            if peaks.wal_bytes <= 0:
                failures.append("the SQLite experiment did not sample positive WAL bytes")
            if sqlite_page_size is not None and disk["page_size"] != sqlite_page_size:
                failures.append(
                    f"SQLite page size after the experiment is {disk['page_size']}, "
                    f"expected {sqlite_page_size}"
                )
        return {
            "machine": machine(),
            "layout": layout or "declared",
            "pages": page_count,
            "link_rows_per_page": LINK_ROWS_PER_PAGE,
            "seconds": round(elapsed, 1),
            "pages_per_s": round(page_count / elapsed, 1),
            "write_seconds": elapsed,
            "pages_per_s_per_5k_window": window_rates(started, resolved_at),
            "link_rows_per_s": round(atomicity["link_rows"] / elapsed),
            "wal_peak_mib": round(peaks.wal_bytes / MIB, 1),
            "wal_peak_bytes": peaks.wal_bytes,
            "wal_bytes_after_close": wal_after_close,
            "rss_peak_mib": round(peaks.rss_bytes / MIB, 1),
            "disk": disk,
            "reader": {**reader_counts, "exit_code": reader.exitcode} if reader else None,
            "atomicity": atomicity,
            "below_floor": failures,
        }


def below_floor(
    pages_per_s: float, peaks: Peaks, reader_read: bool, atomic: bool, *, check_capacity: bool
) -> list[str]:
    failures = []
    if check_capacity and pages_per_s < MIN_PAGES_PER_S:
        failures.append(f"below {MIN_PAGES_PER_S} Pages/s")
    if check_capacity and peaks.wal_bytes > MAX_WAL_MIB * MIB:
        failures.append(f"WAL peak above {MAX_WAL_MIB} MiB")
    if check_capacity and peaks.rss_bytes > MAX_RSS_MIB * MIB:
        failures.append(f"RSS peak above {MAX_RSS_MIB} MiB")
    if not reader_read:
        failures.append("the reader process failed or made no read, so the run had no reader")
    if not atomic:
        failures.append("atomicity check failed")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description="The writer's throughput check (017 D11).")
    parser.add_argument(
        "--pages", type=int, default=PAGES, help="fewer Pages for a smoke run of the script"
    )
    parser.add_argument("--layout", choices=LAYOUTS, help="test a scratch Links layout")
    parser.add_argument("--work-dir", type=Path, help="parent of the temporary Crawl directory")
    parser.add_argument(
        "--sqlite-page-size", type=int, choices=(4096, 16384), help="set the scratch page size"
    )
    parser.add_argument("--no-reader", action="store_true", help="measure the Writer alone")
    args = parser.parse_args()
    page_count = args.pages
    if page_count <= INTERNAL_TARGETS or page_count % INTERNAL_STRIDE == 0:
        parser.error(
            f"--pages must be above {INTERNAL_TARGETS} and not a multiple of {INTERNAL_STRIDE}"
        )
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=args.work_dir, ignore_cleanup_errors=True) as folder:
        report = measure(
            Path(folder),
            page_count,
            args.layout,
            sqlite_page_size=args.sqlite_page_size,
            concurrent_reader=not args.no_reader,
        )
    report["wall_seconds"] = time.perf_counter() - started
    print(json.dumps(report, indent=2))
    sys.exit(1 if report["below_floor"] else 0)


if __name__ == "__main__":
    main()
