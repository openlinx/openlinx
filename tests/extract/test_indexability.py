"""Verify Page Indexability through pure extraction."""

from tests.support.page_data import page_row, unprepared_page_row


def test_plain_200_page_is_indexable() -> None:
    row = page_row(
        "<html><head><title>Plain</title></head><body><p>Just content</p></body></html>",
        url="https://example.test/plain",
    )

    assert (row.indexability, row.indexability_status) == ("indexable", None)


def test_noindex_wins_over_a_canonical() -> None:
    row = page_row(
        '<html><head><title>Old</title><meta name="robots" content="noindex">'
        '<link rel="canonical" href="https://example.test/new"></head>'
        "<body><p>Moved content</p></body></html>",
        url="https://example.test/old",
    )

    assert row.indexability_status == "noindex"


def test_self_referencing_canonical_stays_indexable() -> None:
    row = page_row(
        '<html><head><title>A</title><link rel="canonical" href="https://example.test/a"></head>'
        "<body><p>Article</p></body></html>",
        url="https://example.test/a",
    )

    assert row.indexability == "indexable"


def test_canonical_to_another_url() -> None:
    row = page_row(
        '<html><head><title>A</title><link rel="canonical" href="https://example.test/b"></head>'
        "<body><p>Article</p></body></html>",
        url="https://example.test/a",
    )

    assert row.indexability_status == "canonicalised"


def test_server_error() -> None:
    row = unprepared_page_row(status_code=503)

    assert row.indexability_status == "server_error"


def test_each_status_class_has_its_reason() -> None:
    # A redirect served as HTML, a page removed for good, a transforming proxy's 2xx, a bot
    # block such as LinkedIn's 999, and the last server error code.
    rows = {
        301: unprepared_page_row(status_code=301),
        410: unprepared_page_row(status_code=410),
        203: page_row("<p>Proxied</p>", status_code=203),
        999: unprepared_page_row(status_code=999),
        599: unprepared_page_row(status_code=599),
    }

    assert {
        status: (row.indexability, row.indexability_status) for status, row in rows.items()
    } == {
        301: ("non_indexable", "redirected"),
        410: ("non_indexable", "client_error"),
        203: ("indexable", None),
        999: ("non_indexable", "client_error"),
        599: ("non_indexable", "server_error"),
    }


def test_robots_txt_beats_the_status_code() -> None:
    # Fetched under --ignore-robots, so the response exists while robots.txt disallows it.
    row = unprepared_page_row(status_code=404, blocked_by_robots_txt=True)

    assert row.indexability_status == "blocked_by_robots_txt"


def test_meta_refresh_redirect_is_not_indexable() -> None:
    row = page_row(
        '<html><head><meta http-equiv="refresh" content="0; url=/new"><title>Old</title></head>'
        "<body><p>Moved</p></body></html>",
        url="https://example.test/old",
    )

    assert (row.redirect_type, row.indexability_status) == ("meta_refresh", "redirected")


def test_http_refresh_redirect_is_not_indexable() -> None:
    row = page_row(
        "<html><head><title>Old</title></head><body><p>Moved</p></body></html>",
        headers=(("Refresh", "0; url=/new"),),
        url="https://example.test/old",
    )

    assert (row.redirect_type, row.indexability_status) == ("http_refresh", "redirected")


def test_the_order_decides_between_two_reasons() -> None:
    # Pages that give two reasons each: the earlier step of the order must win.
    reasons = {
        "header noindex, body too large": unprepared_page_row(
            headers=(("X-Robots-Tag", "noindex"),)
        ).indexability_status,
        "404 with a header noindex": unprepared_page_row(
            status_code=404, headers=(("X-Robots-Tag", "noindex"),)
        ).indexability_status,
        "noindex and a meta refresh": page_row(
            '<head><meta name="robots" content="noindex">'
            '<meta http-equiv="refresh" content="0; url=/new"></head>',
            url="https://example.test/old",
        ).indexability_status,
        "a meta refresh and a canonical elsewhere": page_row(
            '<head><meta http-equiv="refresh" content="0; url=/new">'
            '<link rel="canonical" href="/other"></head>',
            url="https://example.test/old",
        ).indexability_status,
    }

    assert reasons == {
        "header noindex, body too large": "noindex",
        "404 with a header noindex": "client_error",
        "noindex and a meta refresh": "noindex",
        "a meta refresh and a canonical elsewhere": "redirected",
    }


def test_no_independent_exclusion() -> None:
    pages = (
        page_row("", status_code=204),
        page_row("<p>Part", status_code=206),
        unprepared_page_row(status_code=304),
    )

    assert [(row.indexability, row.indexability_status) for row in pages] == [
        ("indexable", None),
        ("indexable", None),
        ("indexable", None),
    ]


def test_header_still_excludes_the_cached_page() -> None:
    row = unprepared_page_row(status_code=304, headers=(("X-Robots-Tag", "noindex"),))

    assert (row.indexability, row.indexability_status) == ("non_indexable", "noindex")


def test_reset_content_preserves_an_independent_header_exclusion() -> None:
    plain = page_row("", status_code=205)
    excluded = page_row("", status_code=205, headers=(("X-Robots-Tag", "noindex"),))

    assert (plain.indexability, plain.indexability_status) == ("indexable", None)
    assert (excluded.indexability, excluded.indexability_status) == ("non_indexable", "noindex")


def test_moved_permanently_remains_a_redirect() -> None:
    row = unprepared_page_row(status_code=301, headers=(("Location", "/new"),))

    assert (row.indexability, row.indexability_status) == ("non_indexable", "redirected")
