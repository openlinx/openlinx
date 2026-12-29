"""Select result fields and page items using opaque cursors."""

import base64
import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import orjson

from openlinx.output.codes import INVALID_CURSOR, INVALID_VALUE, UNKNOWN_FIELD
from openlinx.output.diagnostics import OpenLinxError

CURSOR_VERSION = 1
_OFFSET_CURSOR_VERSION = 4
CURSOR_CHARACTERS = re.compile(r"[A-Za-z0-9_-]+")
ALL_FIELDS = "all"


@dataclass(frozen=True)
class Fields:
    available: tuple[str, ...]
    default: tuple[str, ...]

    def to_json(self) -> dict[str, Any]:
        return {"available": list(self.available), "default": list(self.default)}


@dataclass(frozen=True)
class Page:
    items: Sequence[Mapping[str, Any]]
    total: int
    next_cursor: str | None
    # Keys that the JSON result puts before total, such as a version of what is listed.
    header: Mapping[str, Any] = field(default_factory=dict)


def paginate(
    items: Sequence[Mapping[str, Any]],
    *,
    limit: int,
    cursor: str | None,
    fingerprint: str,
    fields: Sequence[str],
    order_digest: str | None = None,
    legacy_fingerprint: str | None = None,
) -> Page:
    start = 0
    if cursor is not None:
        start = decode_cursor(
            cursor, fingerprint, order_digest=order_digest, legacy_fingerprint=legacy_fingerprint
        )
    end = start + limit
    # A limit of 0 asks only for the count, so there is no next page to point to.
    more = limit > 0 and end < len(items)
    next_cursor = encode_offset_cursor(fingerprint, end, order_digest) if more else None
    return Page(project(items[start:end], fields), len(items), next_cursor)


def fingerprint(command: str, selection: Mapping[str, Any]) -> str:
    # Only what selects or orders items: --limit, --fields and --format may change between pages.
    canonical = orjson.dumps([command, selection], option=orjson.OPT_SORT_KEYS)
    return hashlib.sha256(canonical).hexdigest()[:16]


def select_fields(requested: str | None, fields: Fields) -> tuple[str, ...]:
    if requested is None:
        return fields.default
    # Lenient where the meaning is plain, strict where it is not: an empty name is refused.
    names = tuple(dict.fromkeys(name.strip() for name in requested.split(",")))
    if names == (ALL_FIELDS,):
        return fields.available
    if "" in names:
        raise OpenLinxError(
            INVALID_VALUE,
            f"--fields {requested!r} has an empty field name.",
            hint="Separate field names with single commas, such as --fields n,sq.",
        )
    for name in names:
        if name not in fields.available:
            raise OpenLinxError(
                UNKNOWN_FIELD,
                f"This Command has no field {name}.",
                hint=f"Use --fields with any of: {', '.join(fields.available)}, or {ALL_FIELDS}.",
                details={"field": name, "available": list(fields.available)},
            )
    return names


def project(items: Sequence[Mapping[str, Any]], fields: Sequence[str]) -> list[dict[str, Any]]:
    return [{name: item[name] for name in fields} for item in items]


def encode_cursor(fingerprint: str, keyset: Any, *, version: int = CURSOR_VERSION) -> str:
    payload = orjson.dumps({"v": version, "q": fingerprint, "k": keyset})
    # Unpadded URL-safe base64 passes through a shell without quoting.
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def encode_offset_cursor(fingerprint: str, position: int, order_digest: str | None = None) -> str:
    keys: list[int | str] = [position]
    if order_digest is not None:
        keys.append(order_digest)
    payload = orjson.dumps([_OFFSET_CURSOR_VERSION, fingerprint, *keys])
    checksum = hashlib.sha256(payload).hexdigest()
    return encode_cursor(fingerprint, [*keys, checksum], version=_OFFSET_CURSOR_VERSION)


def decode_cursor(
    cursor: str,
    fingerprint: str,
    *,
    order_digest: str | None = None,
    legacy_fingerprint: str | None = None,
) -> int:
    """Validate the cursor envelope, with a list order check once the rows are available."""
    payload = cursor_payload(cursor, fingerprint, legacy_fingerprint=legacy_fingerprint)
    keys = payload["k"]
    # Earlier offsets had no checksum, so a changed index looked like another valid cursor.
    if (
        payload.get("v") != _OFFSET_CURSOR_VERSION
        or not isinstance(keys, list)
        or len(keys) not in (2, 3)
    ):
        raise invalid_cursor()
    position = keys[0]
    saved_order = keys[1] if len(keys) == 3 else None
    if type(position) is not int or position < 1:
        raise invalid_cursor()
    if saved_order is not None and not isinstance(saved_order, str):
        raise invalid_cursor()
    # Canonical encoding also checks the version type, checksum and base64 pad bits.
    if encode_offset_cursor(payload["q"], position, saved_order) != cursor:
        raise invalid_cursor()
    if order_digest is not None and saved_order != order_digest:
        raise OpenLinxError(
            INVALID_CURSOR,
            "The cursor does not match the current order and membership of the list.",
            hint="Repeat the same query without --cursor.",
        )
    return position


def cursor_payload(
    cursor: str, fingerprint: str, *, legacy_fingerprint: str | None = None
) -> dict[str, Any]:
    """Read a cursor envelope bound to this request, leaving its version to the caller."""
    # urlsafe_b64decode would silently drop characters outside the alphabet.
    if not CURSOR_CHARACTERS.fullmatch(cursor):
        raise invalid_cursor()
    try:
        payload = orjson.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except ValueError as error:
        raise invalid_cursor() from error
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("q"), str)
        or payload["q"] not in (fingerprint, legacy_fingerprint)
        or "k" not in payload
    ):
        raise invalid_cursor()
    return payload


def invalid_cursor() -> OpenLinxError:
    """Use the same diagnostic for an invalid envelope or keyset."""
    return OpenLinxError(
        INVALID_CURSOR,
        "The cursor was not made by this request, or it was altered.",
        hint="Pass the next_cursor of the same request, or leave out --cursor to start again.",
    )
