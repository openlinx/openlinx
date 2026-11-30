"""Encode bounded Page cursors and retain support for inline keysets."""

import hashlib
from dataclasses import dataclass
from math import isfinite
from typing import TypeGuard

import orjson

from openlinx.output.paging import CURSOR_VERSION, cursor_payload, encode_cursor, invalid_cursor

_PAGE_CURSOR_VERSION = 2
_NEGATIVE_INFINITY = "-inf"
_POSITIVE_INFINITY = "+inf"

type CursorNumber = int | float | None


@dataclass(frozen=True, slots=True)
class PageAnchor:
    """Identify a Page and preserve its numeric keys at the time it was returned."""

    url_id: int
    numbers: tuple[CursorNumber, ...]


def encode_page_cursor(bound: str, anchor: PageAnchor) -> str:
    # orjson's default representation of infinity is indistinguishable from a NULL key.
    numbers = [_encode_number(value) for value in anchor.numbers]
    payload = orjson.dumps([_PAGE_CURSOR_VERSION, bound, anchor.url_id, numbers])
    checksum = hashlib.sha256(payload).hexdigest()
    return encode_cursor(bound, [anchor.url_id, numbers, checksum], version=_PAGE_CURSOR_VERSION)


def decode_page_cursor(cursor: str, bound: str, key_count: int) -> PageAnchor | list[object]:
    payload = cursor_payload(cursor, bound)
    version, keys = payload.get("v"), payload["k"]
    if not isinstance(keys, list):
        raise invalid_cursor()
    if version == CURSOR_VERSION and len(keys) == key_count:
        return keys
    if version != _PAGE_CURSOR_VERSION or len(keys) != 3:
        raise invalid_cursor()
    url_id, numbers, _ = keys
    if not _sqlite_integer(url_id) or not isinstance(numbers, list):
        raise invalid_cursor()
    anchor = PageAnchor(url_id, tuple(_decode_number(value) for value in numbers))
    # Canonical encoding also checks the checksum and base64 pad bits.
    if encode_page_cursor(bound, anchor) != cursor:
        raise invalid_cursor()
    return anchor


def _encode_number(value: CursorNumber) -> CursorNumber | str:
    if value == float("-inf"):
        return _NEGATIVE_INFINITY
    if value == float("inf"):
        return _POSITIVE_INFINITY
    return value


def _decode_number(value: object) -> CursorNumber:
    if value is None or _sqlite_integer(value) or (isinstance(value, float) and isfinite(value)):
        return value
    if value == _NEGATIVE_INFINITY:
        return float("-inf")
    if value == _POSITIVE_INFINITY:
        return float("inf")
    raise invalid_cursor()


def _sqlite_integer(value: object) -> TypeGuard[int]:
    return type(value) is int and -(2**63) <= value < 2**63
