"""Verify result cursors and paging validation."""

import base64
import hashlib
import re
from typing import Any

import orjson
import pytest

from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.paging import cursor_payload, decode_cursor, encode_cursor, paginate

FINGERPRINT = "0123456789abcdef"
# Payloads of every length modulo 3, and bytes that plain base64 writes as + and /.
KEYSETS: list[Any] = [0, 12, 345, "ÿþ?>", [1, "a"], {"n": 99}]


@pytest.mark.parametrize("keyset", KEYSETS)
def test_cursor_round_trip(keyset: Any) -> None:
    assert cursor_payload(encode_cursor(FINGERPRINT, keyset), FINGERPRINT) == {
        "v": 1,
        "q": FINGERPRINT,
        "k": keyset,
    }


@pytest.mark.parametrize("keyset", KEYSETS)
def test_cursor_characters(keyset: Any) -> None:
    assert re.fullmatch(r"[A-Za-z0-9_-]+", encode_cursor(FINGERPRINT, keyset))


def _base64(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


@pytest.mark.parametrize(
    "cursor",
    [
        "abc",
        "",
        "abcd!",
        _base64(b"not json"),
        _base64(b'{"v":2,"q":"0123456789abcdef","k":1}'),
        _base64(b'{"v":1,"q":"0123456789abcdef"}'),
        _base64(b"[1]"),
        encode_cursor("fedcba9876543210", 1),
    ],
)
def test_undecodable_cursor(cursor: str) -> None:
    with pytest.raises(OpenLinxError) as raised:
        decode_cursor(cursor, FINGERPRINT)

    assert raised.value.code == "invalid_cursor"


@pytest.mark.parametrize("position", ["x", None, 1.5, -3, True, 0])
def test_an_offset_cursor_requires_a_positive_integer_position(position: Any) -> None:
    checksum = hashlib.sha256(orjson.dumps([4, FINGERPRINT, position])).hexdigest()
    cursor = encode_cursor(FINGERPRINT, [position, checksum], version=4)

    with pytest.raises(OpenLinxError) as raised:
        paginate([{"n": 1}], limit=1, cursor=cursor, fingerprint=FINGERPRINT, fields=("n",))

    assert raised.value.code == "invalid_cursor"


@pytest.mark.parametrize(
    "cursor",
    [
        _base64(b'{"v":1,"q":"0123456789abcdef","k":1}'),
        _base64(b'{"v":1,"q":"0123456789abcdef","k":99}'),
        _base64(b'{"v":true,"q":"0123456789abcdef","k":1}'),
    ],
)
def test_offsets_without_a_checksum_require_a_restart(cursor: str) -> None:
    with pytest.raises(OpenLinxError) as raised:
        decode_cursor(cursor, FINGERPRINT)

    assert raised.value.code == "invalid_cursor"


def test_an_offset_cursor_rejects_noncanonical_base64() -> None:
    page = paginate(
        [{"n": n} for n in range(1, 12)],
        limit=10,
        cursor=None,
        fingerprint=FINGERPRINT,
        fields=("n",),
    )
    cursor = page.next_cursor
    assert cursor is not None
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    # This two-character final group has four unused bits.
    assert len(cursor) % 4 == 2
    altered = cursor[:-1] + alphabet[alphabet.index(cursor[-1]) + 1]
    assert base64.urlsafe_b64decode(altered + "==") == base64.urlsafe_b64decode(cursor + "==")
    assert decode_cursor(cursor, FINGERPRINT) == 10

    with pytest.raises(OpenLinxError) as raised:
        decode_cursor(altered, FINGERPRINT)

    assert raised.value.code == "invalid_cursor"
