"""Redact cookie values as the Fetcher decodes response headers."""

import re

from openlinx.store.redaction import REDACTED

_COOKIE_START = re.compile(r"[ \t]*[!#$%&'*+\-.^_`|~0-9A-Za-z]+[ \t]*=")
# Skip a comma only within a complete Expires date. A weekday prefix alone can precede a
# folded cookie, and a lenient date reader can ignore an opaque suffix after a date.
_EXPIRY_OR_COMMA = re.compile(
    r";[ \t]*expires[ \t]*=[ \t]*"
    r"(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|"
    r"fri(?:day)?|sat(?:urday)?|sun(?:day)?),[ \t]*"
    r"[0-9]{1,2}[ \t-]+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[ \t-]+"
    r"[0-9]{2}(?:[0-9]{2})?[ \t]+[0-9]{1,2}:[0-9]{1,2}:[0-9]{1,2}"
    r"(?:[ \t]+(?:gmt|ut|utc|[ecmp][sd]t|[+-][0-9]{4}))?[ \t]*(?=[,;]|\Z)|,",
    re.ASCII | re.IGNORECASE,
)


def redacted_header(name: str, value: str) -> str:
    """The header's value with each cookie value replaced by `***`; any other header as is."""
    match name.lower():
        case "set-cookie":
            return _redacted_set_cookie(value)
        case "cookie":
            return ";".join(_redacted_pair(pair) for pair in value.split(";"))
    return value


def _redacted_set_cookie(value: str) -> str:
    if "," not in value:
        return _redacted_cookie_and_attributes(value)

    parts = []
    start = 0
    for match in _EXPIRY_OR_COMMA.finditer(value):
        if match[0] != ",":
            continue
        part = value[start : match.start()]
        parts.append(_redacted_cookie_and_attributes(part))
        start = match.end()
        # A comma inside quotes or an unnamed continuation gives no safe boundary.
        # The rest may contain a naked value, even in a part that looks like an attribute.
        if part.count('"') % 2 or not _COOKIE_START.match(value, start):
            return ",".join(parts) + f", {REDACTED}"
    parts.append(_redacted_cookie_and_attributes(value[start:]))
    return ",".join(parts)


def _redacted_cookie_and_attributes(value: str) -> str:
    # The cookie value is the text after the first = and before the first ;.
    cookie, separator, attributes = value.partition(";")
    name, equals, _ = cookie.partition("=")
    # Without =, all of it is the value, an empty one included.
    return (f"{name}={REDACTED}" if equals else REDACTED) + separator + attributes


def _redacted_pair(pair: str) -> str:
    name, equals, _ = pair.partition("=")
    if equals:
        return f"{name}={REDACTED}"
    if not pair.strip():
        return pair
    # A pair without = is a value alone; the space that sets it apart from the last one stays.
    return pair[: len(pair) - len(pair.lstrip())] + REDACTED
