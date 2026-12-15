"""Verify redirect target selection through pure logic."""

import pytest

from openlinx.crawl.following import redirect_target
from openlinx.crawl.scope import scope_rules
from openlinx.crawl.urls import NormalizedUrl, strip_params_pattern

_URL = NormalizedUrl("http://site.test/dir/page")

# A status, a Location header as received, and the target, None for no target.
_TARGETS = [
    (301, "/new", "http://site.test/new"),
    (302, "next", "http://site.test/dir/next"),
    (303, "//other.test/a", "http://other.test/a"),
    (307, "https://site.test/b", "https://site.test/b"),
    (308, "HTTP://SITE.TEST/c", "http://site.test/c"),
    (302, None, None),
    (300, "/choices", None),
    (304, "/cached", None),
    (305, "/proxy", None),
    (200, "/new", None),
    (301, "mailto:sales@site.test", None),
    (301, "ftp://site.test/file", None),
    (301, "http://[unclosed/", None),
    (301, "http://user:secret@site.test/", None),
]


@pytest.mark.parametrize(("status_code", "location", "target"), _TARGETS)
def test_a_redirect_gives_the_http_url_its_location_names_or_no_target(
    status_code: int, location: str | None, target: str | None
) -> None:
    assert redirect_target(_URL, status_code, location, None) == target


@pytest.mark.parametrize(
    ("location", "target", "in_scope"),
    [
        ("a//b", "http://site.test/shop/a//b", True),
        ("a/b", "http://site.test/shop/a/b", True),
        ("a//../b", "http://site.test/shop/a/b", True),
        ("x/%2e%2e/../m", "http://site.test/m", False),
        ("x//%2E", "http://site.test/shop/x//", True),
        ("..//q", "http://site.test//q", False),
        ("?", "http://site.test/shop/page", True),
        ("?#fragment", "http://site.test/shop/page", True),
        ("#fragment", "http://site.test/shop/page?q=1", True),
        ("", "http://site.test/shop/page?q=1", True),
        ("?z=2&utm_id=42&q=%2f%3f%23", "http://site.test/shop/page?z=2&q=%2F%3F%23", True),
        ("/shop/a%2Fb//c?z=2&a=1", "http://site.test/shop/a%2Fb//c?z=2&a=1", True),
        ("//other.test/a//b?z=2&a=1", "http://other.test/a//b?z=2&a=1", False),
        ("https://site.test/shop/a//b", "https://site.test/shop/a//b", True),
    ],
)
def test_relative_location_preserves_path_and_query_before_scope(
    location: str, target: str, in_scope: bool
) -> None:
    source = NormalizedUrl("http://site.test/shop/page?q=1")
    scope = scope_rules(source, scope="subfolder")

    resolved = redirect_target(source, 302, location, strip_params_pattern(["utm_*"]))

    assert resolved is not None
    assert (resolved, scope.decide(resolved).in_scope) == (target, in_scope)
