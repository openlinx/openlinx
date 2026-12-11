"""Synchronize public Crawl Commands with a fixture site and committed Pages."""

import time
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

from tests.fixture_site.server import ServerHandle
from tests.support.cli import PROCESS_TIMEOUT
from tests.support.crawls import query


def pass_barrier(site: ServerHandle, path: str) -> None:
    with closing(
        HTTPConnection("127.0.0.1", urlsplit(site.base_url).port, timeout=PROCESS_TIMEOUT)
    ) as connection:
        connection.request("GET", path)
        with connection.getresponse() as response:
            assert (response.status, response.read()) == (200, b"ready")


def await_pages(crawl_file: Path, count: int) -> None:
    deadline = time.monotonic() + PROCESS_TIMEOUT
    while query(crawl_file, "SELECT count(*) FROM pages")[0][0] < count:
        assert time.monotonic() < deadline, f"fewer than {count} Pages were committed"
        time.sleep(0.05)


def await_end(crawl_file: Path, state: str) -> None:
    deadline = time.monotonic() + PROCESS_TIMEOUT
    while query(crawl_file, "SELECT state FROM crawl") != [(state,)]:
        assert time.monotonic() < deadline, f"Crawl did not reach {state}"
        time.sleep(0.05)
