"""Encode display data when a POSIX string contains an undecodable byte."""

from typing import Any

import orjson

from openlinx.json_numbers import encode_json


def display_text(text: str) -> str:
    """Keep valid Unicode and render surrogates as literal ASCII escapes."""
    return text.encode("utf-8", errors="backslashreplace").decode("utf-8")


def json_bytes(value: Any) -> bytes:
    try:
        return orjson.dumps(value)
    except TypeError as error:
        if str(error) not in (
            "str is not valid UTF-8: surrogates not allowed",
            "Integer exceeds 64-bit range",
        ):
            raise
    # Sanitize the display copy before wide integer fallback can encounter a surrogate.
    return encode_json(_display_value(value))


def _display_value(value: Any) -> Any:
    if isinstance(value, str):
        return display_text(value)
    if isinstance(value, dict):
        return {_display_value(key): _display_value(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_display_value(item) for item in value]
    return value
