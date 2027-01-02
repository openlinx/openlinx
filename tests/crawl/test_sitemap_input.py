"""Read the locations of one sitemap after HTTP content decoding."""

import gzip

from openlinx.crawl.sitemap_input import Sitemap, read_sitemap


def test_a_plain_text_sitemap_is_read() -> None:
    result = read_sitemap(b"http://site.test/a\nhttp://site.test/b\n")

    assert result == Sitemap("urlset", ("http://site.test/a", "http://site.test/b"))


def test_mixed_text_sitemap_line_endings_can_cross_gzip_members() -> None:
    first = b"http://site.test/a\rhttp://site.test/b\r"
    second = b"\nhttp://site.test/c\nhttp://site.test/d"

    result = read_sitemap(gzip.compress(first) + gzip.compress(second))

    assert result == Sitemap(
        "urlset",
        ("http://site.test/a", "http://site.test/b", "http://site.test/c", "http://site.test/d"),
    )


def test_only_direct_locations_in_the_sitemap_namespace_supply_seeds() -> None:
    result = read_sitemap(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        b'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1" '
        b'xmlns:xhtml="http://www.w3.org/1999/xhtml">'
        b"<url><loc> https://site.test/a%2Fb?x=3&amp;y=4 </loc>"
        b"<image:image><image:loc>https://cdn.test/a.jpg</image:loc></image:image>"
        b"<image:loc>https://cdn.test/b.jpg</image:loc>"
        b'<xhtml:link rel="alternate" href="https://other.test/fr"/>'
        b"<extra><loc>https://other.test/extra</loc></extra></url>"
        b"<url><loc>https://site.test/a/b</loc></url></urlset>"
    )

    assert result == Sitemap("urlset", ("https://site.test/a%2Fb?x=3&y=4", "https://site.test/a/b"))


def test_a_prefixed_index_only_lists_sitemap_files() -> None:
    result = read_sitemap(
        b'<s:sitemapindex xmlns:s="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<s:sitemap><s:loc>https://site.test/z</s:loc></s:sitemap>"
        b"<s:url><s:loc>https://other.test/</s:loc></s:url>"
        b"<s:sitemap><s:loc>https://site.test/a</s:loc></s:sitemap></s:sitemapindex>"
    )

    assert result == Sitemap("sitemapindex", ("https://site.test/z", "https://site.test/a"))


def test_a_document_cannot_expand_entities_to_supply_locations() -> None:
    result = read_sitemap(
        b'<!DOCTYPE urlset [<!ENTITY origin "https://other.test">]>'
        b"<urlset><url><loc>&origin;/private</loc></url></urlset>"
    )

    assert result == "invalid"


def test_a_failed_xml_read_exposes_no_partial_locations() -> None:
    for body in (
        b'<?xml version="1.0" encoding="made-up"?><urlset/>',
        b'<?xml version="1.0" encoding="utf-7"?><urlset/>',
        b"<urlset><url><loc>http://site.test/a</loc></url>",
        b"<html><body>Unavailable</body></html>",
    ):
        assert read_sitemap(body) == "invalid"


def test_gzip_is_recognised_by_content_and_checked_through_the_last_member() -> None:
    body = gzip.compress(b"\xef\xbb\xbfhttp://site.test/a\r\n") + gzip.compress(
        b"http://site.test/b\r\n"
    )

    assert read_sitemap(body) == Sitemap("urlset", ("http://site.test/a", "http://site.test/b"))
    assert read_sitemap(body[:-1]) == "invalid"


def test_a_declaration_can_span_several_gzip_members() -> None:
    parts = (
        b"<!DOC",
        b"T",
        b'YPE urlset [<!ENTITY name "abc">]>',
        b"<urlset><url><loc>http://site.test/&name;</loc></url></urlset>",
    )

    assert read_sitemap(b"".join(gzip.compress(part) for part in parts)) == "invalid"


def test_gzip_boundaries_do_not_change_xml_detection() -> None:
    body = (
        gzip.compress(b"\xef")
        + gzip.compress(b"\xbb\xbf \n")
        + gzip.compress(b"<urlset><url><loc>http://site.test/a</loc></url></urlset>")
    )

    assert read_sitemap(body) == Sitemap("urlset", ("http://site.test/a",))


def test_the_expansion_budget_covers_all_gzip_members() -> None:
    mib = 1024 * 1024
    padding = gzip.compress(b" " * mib, compresslevel=1)
    last = gzip.compress(b"http://site.test/a".rjust(mib, b" "), compresslevel=1)
    body = padding * 99 + last

    assert read_sitemap(body) == Sitemap("urlset", ("http://site.test/a",))
    assert read_sitemap(body + gzip.compress(b"")) == Sitemap("urlset", ("http://site.test/a",))
    assert read_sitemap(body + gzip.compress(b"x")) == "too_large"
