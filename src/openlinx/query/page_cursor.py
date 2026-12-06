"""Encode bounded Page cursors and retain support for inline keysets."""

import hashlib
import re
from dataclasses import dataclass
from math import isfinite
from typing import TypeGuard

import orjson

from openlinx.output.paging import CURSOR_VERSION, cursor_payload, encode_cursor, invalid_cursor

_PAGE_CURSOR_VERSION = 2
_INLINK_CURSOR_VERSION = 3
_SHA256 = re.compile(r"[0-9a-f]{64}")
_NEGATIVE_INFINITY = "-inf"
_POSITIVE_INFINITY = "+inf"

type CursorNumber = int | float | None


@dataclass(frozen=True, slots=True)
class PageAnchor:
    """Identify a Page and preserve its numeric keys at the time it was returned."""

    url_id: int
    numbers: tuple[CursorNumber, ...]
    inlink_digest: str | None = None


def encode_page_cursor(bound: str, anchor: PageAnchor) -> str:
    # orjson's default representation of infinity is indistinguishable from a NULL key.
    numbers = [_encode_number(value) for value in anchor.numbers]
    keys: list[object] = [anchor.url_id, numbers]
    version = _PAGE_CURSOR_VERSION
    if anchor.inlink_digest is not None:
        version = _INLINK_CURSOR_VERSION
        keys.append(anchor.inlink_digest)
    payload = orjson.dumps([version, bound, *keys])
    checksum = hashlib.sha256(payload).hexdigest()
    return encode_cursor(bound, [*keys, checksum], version=version)


def decode_page_cursor(cursor: str, bound: str, key_count: int) -> PageAnchor | list[object]:
    payload = cursor_payload(cursor, bound)
    version, keys = payload.get("v"), payload["k"]
    if not isinstance(keys, list):
        raise invalid_cursor()
    if version == CURSOR_VERSION and len(keys) == key_count:
        return keys
    if version == _PAGE_CURSOR_VERSION and len(keys) == 3:
        digest = None
    elif version == _INLINK_CURSOR_VERSION and len(keys) == 4:
        digest = keys[2]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise invalid_cursor()
    else:
        raise invalid_cursor()
    url_id, numbers = keys[:2]
    if not _sqlite_integer(url_id) or not isinstance(numbers, list):
        raise invalid_cursor()
    anchor = PageAnchor(url_id, tuple(_decode_number(value) for value in numbers), digest)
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
