"""Read the locations of one sitemap independently of its URL and HTTP media type."""

import re
import zlib
from codecs import BOM_UTF8
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain
from typing import Literal
from xml.etree import ElementTree

from openlinx.crawl.urls import InvalidUrl, Seed, normalize_url

SITEMAP_LIMIT = 100 * 1024 * 1024
INDEX_LEVELS = 3
_BLOCK = 64 * 1024
_DOCTYPE = b"<!DOCTYPE"
_NAMESPACE = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
type SitemapKind = Literal["urlset", "sitemapindex"]
type SitemapProblem = Literal["invalid", "too_large"]


@dataclass(frozen=True)
class Sitemap:
    kind: SitemapKind
    locations: tuple[str, ...]


class _TooLarge(ValueError):
    """The reader exhausted the expansion budget before the end of the file."""


def sitemap_locations(
    body: bytes, strip_params: re.Pattern[str] | None
) -> tuple[SitemapKind, tuple[Seed, ...]] | SitemapProblem:
    """Keep the original spellings and order, including repeated normalised URLs."""
    document = read_sitemap(body)
    if not isinstance(document, Sitemap):
        return document
    entries = tuple(
        Seed(given, key)
        for given in document.locations
        if not isinstance(key := normalize_url(given, strip_params), InvalidUrl)
    )
    # Treat a text error page returned with HTTP 200 as a failed input.
    if document.locations and not entries:
        return "invalid"
    return document.kind, entries


def read_sitemap(body: bytes) -> Sitemap | SitemapProblem:
    if len(body) > SITEMAP_LIMIT:
        return "too_large"
    blocks = _blocks(body)
    try:
        first = _first_content(blocks)
        data = chain((first,), blocks)
        if first.startswith(b"<"):
            return _xml(data)
        return Sitemap("urlset", tuple(_text(data)))
    except _TooLarge:
        return "too_large"
    # Unknown and unsupported encoding declarations surface separately from malformed XML.
    except (ElementTree.ParseError, LookupError, ValueError, zlib.error):
        return "invalid"


def _first_content(blocks: Iterator[bytes]) -> bytes:
    # A gzip member can end inside the BOM or before the first XML tag.
    prefix = b""
    for block in blocks:
        prefix += block
        if len(prefix) >= len(BOM_UTF8):
            break
    first = prefix.removeprefix(BOM_UTF8).lstrip()
    while not first:
        if not (block := next(blocks, b"")):
            break
        first = block.lstrip()
    return first


def _text(blocks: Iterator[bytes]) -> Iterator[str]:
    # Split before decoding so a read boundary may fall inside a UTF-8 character.
    pending = bytearray()
    for block in blocks:
        # A CRLF split across blocks adds an empty line, which is ignored below.
        lines = block.replace(b"\r", b"\n").split(b"\n")
        tail = lines.pop()
        for line in lines:
            pending.extend(line)
            if location := pending.decode().strip():
                yield location
            pending.clear()
        pending.extend(tail)
    if location := pending.decode().strip():
        yield location


def _blocks(body: bytes) -> Iterator[bytes]:
    if not body.startswith(b"\x1f\x8b"):
        for start in range(0, len(body), _BLOCK):
            yield body[start : start + _BLOCK]
        return
    # Bound input as well as output. Each gzip member can copy its unused input.
    remaining = SITEMAP_LIMIT
    offset = 0
    while offset < len(body):
        member = zlib.decompressobj(16 + zlib.MAX_WBITS)
        while not member.eof:
            chunk = body[offset : offset + _BLOCK]
            if not chunk:
                raise ValueError("Incomplete gzip member")
            # At the cap a trailer or an empty member still fits. Zero would remove
            # the zlib limit, so ask for a single byte to detect overflow.
            output = member.decompress(chunk, min(_BLOCK, remaining + 1))
            if len(output) > remaining:
                raise _TooLarge
            offset += len(chunk) - len(member.unused_data or member.unconsumed_tail)
            if output:
                remaining -= len(output)
                yield output


def _events(blocks: Iterator[bytes]) -> Iterator[tuple[str, ElementTree.Element]]:
    parser: ElementTree.XMLPullParser[ElementTree.Element] = ElementTree.XMLPullParser(
        events=("start", "end")
    )
    previous = b""
    for block in chain(blocks, (b"",)):
        # Refuse DTDs even across reads. NULs would let a multi-byte XML encoding
        # hide a declaration from the UTF-8 check.
        window = previous + block
        if _DOCTYPE in window or b"\0" in block:
            raise ValueError("Unsupported sitemap XML")
        previous = window[1 - len(_DOCTYPE) :]
        if block:
            parser.feed(block)
        else:
            parser.close()
        for event in parser.read_events():
            if len(event) != 2 or not isinstance(event[1], ElementTree.Element):
                raise RuntimeError("The XML reader requested only element events.")
            yield event[0], event[1]


def _xml(blocks: Iterator[bytes]) -> Sitemap | Literal["invalid"]:
    events = _events(blocks)
    _, root = next(events)
    namespace = _NAMESPACE if root.tag.startswith(_NAMESPACE) else ""
    kind: SitemapKind
    if root.tag == namespace + "urlset":
        kind, entry = "urlset", namespace + "url"
    elif root.tag == namespace + "sitemapindex":
        kind, entry = "sitemapindex", namespace + "sitemap"
    else:
        return "invalid"
    locations: list[str] = []
    depth = 1
    for event, node in events:
        if event == "start":
            depth += 1
            continue
        if depth == 2:
            if node.tag == entry:
                # Media and alternate languages can declare their own URLs in each entry.
                loc = node.find(namespace + "loc")
                if loc is not None and not len(loc) and loc.text:
                    locations.append(loc.text.strip())
            root.clear()
        depth -= 1
    return Sitemap(kind, tuple(locations))
