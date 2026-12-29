"""Reproduce the four-Page site and unpack its RC1 Crawls."""

import gzip
from pathlib import Path
from typing import Literal

from tests.fixture_site.routes import Page, Site, Status


def copy_rc1(file: Path, sample: Literal["four", "pending"]) -> None:
    archive = Path(__file__).with_name("fixtures") / f"rc1-{sample}.sqlite.gz"
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("xb") as destination:
        destination.write(gzip.decompress(archive.read_bytes()))


def four_page_site() -> Site:
    return Site(
        {
            "/": Page(
                body='<p>blank</p><a href="/a-empty">Open</a><a href="/b-part">Open</a>'
                '<a href="/c-cached">Open</a>'
            ),
            "/a-empty": Status(204, content_type="text/html"),
            "/b-part": Status(
                206,
                body="<html><head><!--ABCDEFGHIJK",
                headers=[("Content-Range", "bytes 0-26/1362")],
            ),
            "/c-cached": Status(304, content_type="text/html", headers=[("Location", "/wrong")]),
        }
    )
