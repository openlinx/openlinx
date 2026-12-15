"""Verify cookie values are redacted before storage."""

import pytest

from openlinx.crawl.fetch.cookies import redacted_header


def test_a_cookie_header_is_redacted_pair_by_pair() -> None:
    assert redacted_header("Cookie", "a=1; b=2") == "a=***; b=***"


@pytest.mark.parametrize(
    ("name", "value", "stored"),
    [
        # A value with no = before its first ; is all value: *** and its attributes.
        ("Set-Cookie", "abc123; Path=/; Secure", "***; Path=/; Secure"),
        ("Set-Cookie", "; Path=/", "***; Path=/"),
        ("set-cookie", "sid=abc123; Path=/", "sid=***; Path=/"),
        # The value runs from the first = to the first ;, an = inside it included.
        ("Set-Cookie", "prefs=lang=en; Max-Age=3600", "prefs=***; Max-Age=3600"),
        ("COOKIE", "session=x7f; theme=dark", "session=***; theme=***"),
        ("Cookie", "lang=en; 9f2c", "lang=***; ***"),
        ("Cookie", "lang=en;", "lang=***;"),
        ("X-Session", "sid=abc123", "sid=abc123"),
    ],
)
def test_each_cookie_value_is_redacted_and_the_rest_kept(
    name: str, value: str, stored: str
) -> None:
    assert redacted_header(name, value) == stored


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        ("a=first, b=second; Secure, c=third", "a=***, b=***; Secure, c=***"),
        ("a=first; Path=/, b=second; Secure", "a=***; Path=/, b=***; Secure"),
        ("first, b=second; Path=/", "***, b=***; Path=/"),
        ("a=first; HttpOnly, nameless; Path=/opaque", "a=***; HttpOnly, ***"),
        ('a="first, suspect=second"; Path=/, b=third', "a=***, ***"),
        ("a=first; Expires=Wed, b=second; Secure", "a=***; Expires=Wed, b=***; Secure"),
        (
            "a=first; Expires=Wed, 21 Oct 2026 07:28:00 GMT, b=second; Secure",
            "a=***; Expires=Wed, 21 Oct 2026 07:28:00 GMT, b=***; Secure",
        ),
        (
            "a=first; expires=Thursday, 01-Jan-70 00:00:01 GMT; Priority=High; Path=/shop",
            "a=***; expires=Thursday, 01-Jan-70 00:00:01 GMT; Priority=High; Path=/shop",
        ),
        (
            "a=first; Expires=Wed, 21 Oct 2026 07:28:00 GMT hidden; Path=/opaque",
            "a=***; Expires=Wed, ***",
        ),
    ],
)
def test_set_cookie_redaction_treats_folded_values_and_expiry_dates_separately(
    raw: str, stored: str
) -> None:
    assert redacted_header("Set-Cookie", raw) == stored
