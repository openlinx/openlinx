"""Declare fixture sites as data mapping paths to routes."""

import gzip
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

# Fixed, never `mimetypes`: on Windows that reads the registry and differs between machines.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".xml": "application/xml",
}
DEFAULT_CONTENT_TYPE = "application/octet-stream"


@dataclass(frozen=True, kw_only=True)
class RouteOptions:
    headers: Sequence[tuple[str, str]] = ()
    content_type: str | None = None
    delay: float = 0.0
    hang: bool = False
    reset_before_headers: bool = False
    # Send the headers and this many bytes of the body, then reset the connection.
    reset_after: int | None = None
    # Send the headers, then never the body.
    stall_body: bool = False
    # Send the headers, then the body one byte every 100 ms, never ending.
    trickle: bool = False
    # Answer only once the site has received a request for this path, then after `delay`.
    after: str | None = None


@dataclass(frozen=True)
class Page(RouteOptions):
    file: str | None = None
    body: str | None = None
    template: bool = False

    def __post_init__(self) -> None:
        if (self.file is None) == (self.body is None):
            raise ValueError("a Page takes exactly one of file= and body=")


@dataclass(frozen=True)
class Status(RouteOptions):
    code: int
    # Served as text/html, as an error page is; None answers with an empty body.
    body: str | None = None
    # The status line's reason phrase; None answers the standard one.
    reason: str | None = None


@dataclass(frozen=True)
class Bytes(RouteOptions):
    body: bytes


@dataclass(frozen=True)
class Redirect(RouteOptions):
    location: str
    status: int = 301


@dataclass(frozen=True)
class Robots(RouteOptions):
    text: str


@dataclass(frozen=True)
class Sitemap(RouteOptions):
    paths: Sequence[str]


@dataclass(frozen=True)
class SitemapIndex(RouteOptions):
    paths: Sequence[str]


@dataclass(frozen=True)
class LargeFile(RouteOptions):
    """`size` bytes of the pattern 0, 1, ..., 255, 0, 1, ..., streamed."""

    size: int


Answer = Page | Status | Bytes | Redirect | Robots | Sitemap | SitemapIndex | LargeFile


@dataclass(frozen=True)
class Responses:
    """One path's answers in turn, one per request to it, the last repeated after that."""

    answers: Sequence[Answer]

    def __post_init__(self) -> None:
        if not self.answers:
            raise ValueError("Responses takes at least one answer")


Route = Answer | Responses


def redirect_chain(prefix: str, hops: int, to: str) -> dict[str, Route]:
    """`<prefix>1` -> `<prefix>2` -> ... -> `<prefix><hops>` -> `to`."""
    targets = [f"{prefix}{n}" for n in range(2, hops + 1)] + [to]
    return {f"{prefix}{n}": Redirect(target) for n, target in enumerate(targets, start=1)}


def oversized_sitemap() -> Bytes:
    """Serve 110 MiB of spaces as a gzip file without buffering the expanded body."""
    body = BytesIO()
    block = b" " * (1024 * 1024)
    with gzip.GzipFile(fileobj=body, mode="wb", compresslevel=1, mtime=0) as stream:
        for _ in range(110):
            stream.write(block)
    return Bytes(body.getvalue(), content_type="application/gzip")


@dataclass(frozen=True)
class Site:
    routes: dict[str, Route] = field(default_factory=dict)
    root: Path | None = None
    resolve: Callable[[str], Route | None] | None = None

    def __post_init__(self) -> None:
        reads_files = any(isinstance(r, Page) and r.file is not None for r in self.routes.values())
        if reads_files and self.root is None:
            raise ValueError("a Site with Page(file=...) routes needs root=")
