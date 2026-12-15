"""Verify HTML Link discovery through pure logic."""

from datetime import UTC, datetime

import msgspec
import pytest
from hypothesis import given
from hypothesis import strategies as st

from openlinx.crawl.fetch.fetcher import FetchResult
from openlinx.crawl.pages.links import links_in_tree, locate_links, parse_html
from openlinx.crawl.pages.preparation import PageSettings, prepare_page, response_links
from openlinx.crawl.references import DiscoveredLink
from openlinx.crawl.scope import scope_rules
from openlinx.crawl.urls import NormalizedUrl
from tests.support.pages import page_links

SITE = NormalizedUrl("http://site.test/")


def _links(html: str, url: NormalizedUrl = SITE) -> list[DiscoveredLink]:
    return list(page_links(html.encode(), "text/html", url))


_NAV_MAIN = '<nav><a href="/same">Nav</a></nav><main><a href="/same">Main</a></main>'
_LINK_HEADERS = (("Link", '</c>; rel="canonical", </next>; rel="next"'),)


def _links_with_headers(html: str, headers: tuple[tuple[str, str], ...]) -> list[DiscoveredLink]:
    response = FetchResult(
        status_code=200,
        reason="OK",
        headers=(("Content-Type", "text/html"), *headers),
        body=html.encode(),
        fetched_at=datetime(2026, 10, 27, tzinfo=UTC),
        response_time_ms=1,
    )
    scope = scope_rules(SITE)
    settings = PageSettings(scope=scope, strip_params=None)
    prepared = prepare_page(SITE, response, settings)
    return list(response_links(SITE, response, scope, None) + prepared.html_links)


@pytest.mark.parametrize(
    ("html", "headers", "kept"),
    [
        pytest.param(_NAV_MAIN, (), (0,), id="dropped-tail"),
        pytest.param(_NAV_MAIN, (), (1,), id="second-only"),
        pytest.param(_NAV_MAIN, _LINK_HEADERS, (2, 3), id="omitted-headers"),
        pytest.param("", _LINK_HEADERS, (), id="omitted-all-header-only"),
        pytest.param("", _LINK_HEADERS, (0,), id="header-only-dropped-tail"),
    ],
)
def test_a_subset_of_a_page_s_links_is_refused(
    html: str, headers: tuple[tuple[str, str], ...], kept: tuple[int, ...]
) -> None:
    links = _links_with_headers(html, headers)

    with pytest.raises(RuntimeError, match=r"^pass every Link of the Page; filter after locating$"):
        locate_links(parse_html(html), [links[index] for index in kept], expected_total=len(links))


def test_links_out_of_ordinal_order_are_refused() -> None:
    links = _links(_NAV_MAIN)

    with pytest.raises(RuntimeError, match=r"^pass every Link of the Page; filter after locating$"):
        locate_links(parse_html(_NAV_MAIN), reversed(links), expected_total=2)


def test_header_links_after_html_links_are_refused() -> None:
    links = _links_with_headers(_NAV_MAIN, (("Link", '</c>; rel="canonical"'),))
    reordered = [
        msgspec.structs.replace(links[1], ordinal=1),
        msgspec.structs.replace(links[2], ordinal=2),
        msgspec.structs.replace(links[0], ordinal=3),
    ]

    with pytest.raises(RuntimeError, match=r"^pass every Link of the Page; filter after locating$"):
        locate_links(parse_html(_NAV_MAIN), reordered, expected_total=3)


def test_an_empty_page_has_no_link_locations() -> None:
    links = _links_with_headers("", ())

    assert locate_links(parse_html(""), links, expected_total=0) == {}


def test_complete_links_are_located_by_ordinal_after_the_headers() -> None:
    links = _links_with_headers(_NAV_MAIN, (("Link", '</c>; rel="canonical"'),))

    located = locate_links(parse_html(_NAV_MAIN), links, expected_total=3)

    assert [
        (
            ordinal,
            location.element.text(),
            location.placing.parent.tag if location.placing.parent is not None else None,
        )
        for ordinal, location in located.items()
    ] == [(2, "Nav", "nav"), (3, "Main", "main")]


def test_a_complete_header_only_page_has_no_dom_locations() -> None:
    links = _links_with_headers("", _LINK_HEADERS)

    assert locate_links(parse_html(""), links, expected_total=2) == {}


def test_a_relative_link_is_resolved_against_the_base_href() -> None:
    links = _links('<base href="http://site.test/docs/"><a href="guide">Guide</a>')

    assert [
        (
            link.type,
            link.target,
            link.raw,
            link.element,
            link.attribute,
            link.rel,
            link.nofollow,
            link.skip_reason,
            link.declared_in,
            link.ordinal,
            link.is_internal,
        )
        for link in links
    ] == [
        (
            "hyperlink",
            "http://site.test/docs/guide",
            "guide",
            "a",
            "href",
            (),
            False,
            None,
            "body",
            1,
            True,
        )
    ]


@pytest.mark.parametrize(
    ("base", "target"),
    [
        ("docs//", "http://site.test/shop/docs//guide"),
        ("docs//..", "http://site.test/shop/docs/guide"),
        ("docs//%2E%2e", "http://site.test/shop/docs/guide"),
        ("https://other.test/docs/..", "https://other.test/guide"),
    ],
)
def test_the_base_path_is_resolved_before_merging_an_html_link(base: str, target: str) -> None:
    links = _links(
        f'<base href="{base}"><a href="guide">Guide</a>',
        NormalizedUrl("http://site.test/shop/page?q=1"),
    )

    assert [(link.ordinal, link.target) for link in links] == [(1, target)]


def test_each_link_comes_with_its_element_and_the_element_that_places_it() -> None:
    # A responsive image, a reference that resolves to nothing, and a tracking pixel in a
    # footer's noscript, whose Link comes from the noscript's text.
    html = (
        '<main><img src="/a.png" srcset="/a-2x.png 2x" alt="A"><a href="http://[bad">x</a>'
        '<a href="/b">B</a></main><footer><noscript><img src="/pixel.gif" alt=""></noscript>'
        "</footer>"
    )
    links = _links(html)
    located = locate_links(parse_html(html), links, expected_total=4)

    assert [
        (
            link.ordinal,
            located[link.ordinal].element.attributes.get(link.attribute or ""),
            located[link.ordinal].placing.tag,
        )
        for link in links
    ] == [
        (1, "/a.png", "img"),
        (2, "/a-2x.png 2x", "img"),
        (3, "/b", "a"),
        (4, "/pixel.gif", "noscript"),
    ]


def test_a_link_the_tree_does_not_hold_is_an_error() -> None:
    with pytest.raises(RuntimeError, match="link 2 is not in the tree"):
        locate_links(
            parse_html('<a href="/a">A</a>'),
            _links('<a href="/a">A</a><a href="/b">'),
            expected_total=2,
        )


def _found(html: str, url: NormalizedUrl = SITE) -> list[tuple[str, str]]:
    return [(link.type, link.target) for link in _links(html, url)]


def test_every_srcset_candidate_is_an_image_link() -> None:
    found = _found('<img src="/a.png" srcset="/a-2x.png 2x, /a-3x.png 3x">')

    assert found == [
        ("image", "http://site.test/a.png"),
        ("image", "http://site.test/a-2x.png"),
        ("image", "http://site.test/a-3x.png"),
    ]


def test_video_and_audio_sources_are_video_and_audio_links() -> None:
    found = _found(
        '<video src="/v.mp4"><track src="/v.vtt"></video><audio><source src="/a.mp3"></audio>'
    )

    assert found == [
        ("video", "http://site.test/v.mp4"),
        ("video", "http://site.test/v.vtt"),
        ("audio", "http://site.test/a.mp3"),
    ]


def test_rel_previous_is_a_pagination_link() -> None:
    found = _found('<link rel="previous" href="/p1">', NormalizedUrl("http://site.test/p2"))

    assert found == [("pagination", "http://site.test/p1")]


def test_a_link_element_of_another_rel_is_a_misc_link() -> None:
    found = _found(
        '<link rel="icon" href="/favicon.ico"><link rel="preconnect" href="https://cdn.site.test">'
    )

    assert found == [("misc", "http://site.test/favicon.ico")]


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ('<area href="/m">', ("hyperlink", "area", "href", "http://site.test/m")),
        ('<link rel="next" href="/p3">', ("pagination", "link", "href", "http://site.test/p3")),
        ('<link rel="prev" href="/p1">', ("pagination", "link", "href", "http://site.test/p1")),
        (
            '<link rel="alternate" hreflang="de" href="/de/">',
            ("hreflang", "link", "href", "http://site.test/de/"),
        ),
        (
            '<link rel="alternate" media="only screen and (max-width: 640px)" href="/m/">',
            ("mobile_alternate", "link", "href", "http://site.test/m/"),
        ),
        (
            '<link rel="canonical" href="/c">',
            ("canonical", "link", "href", "http://site.test/c"),
        ),
        (
            '<link rel="alternate" type="application/rss+xml" href="/feed">',
            ("misc", "link", "href", "http://site.test/feed"),
        ),
        (
            '<link rel="Alternate StyleSheet" href="/s.css">',
            ("css", "link", "href", "http://site.test/s.css"),
        ),
        ('<iframe src="/f"></iframe>', ("iframe", "iframe", "src", "http://site.test/f")),
        (
            '<frameset><frame src="/f"></frameset>',
            ("iframe", "frame", "src", "http://site.test/f"),
        ),
        ('<script src="/s.js"></script>', ("javascript", "script", "src", "http://site.test/s.js")),
        ('<embed src="/e.swf">', ("media", "embed", "src", "http://site.test/e.swf")),
        ('<object data="/o.bin"></object>', ("media", "object", "data", "http://site.test/o.bin")),
        ('<video poster="/p.png"></video>', ("image", "video", "poster", "http://site.test/p.png")),
        (
            '<picture><source srcset="/w.webp 1x"></picture>',
            ("image", "source", "srcset", "http://site.test/w.webp"),
        ),
        (
            '<video><track src="/t.vtt" srcset="/x.png 1x"></video>',
            ("video", "track", "src", "http://site.test/t.vtt"),
        ),
        ('<a href="">Here</a>', ("hyperlink", "a", "href", "http://site.test/")),
    ],
)
def test_each_element_gives_its_link_type(html: str, expected: tuple[str, ...]) -> None:
    found = [(link.type, link.element, link.attribute, link.target) for link in _links(html)]

    assert found == [expected]


@pytest.mark.parametrize(
    "html",
    [
        '<base href="javascript:void(0)"><a href="guide">Guide</a>',
        '<a href="//">x</a>',
        '<img src="">',
        '<script src=" "></script>',
        '<embed src="">',
        '<object data=""></object>',
        '<video poster=""></video>',
        '<link rel="stylesheet" href="">',
    ],
)
def test_references_that_name_no_file_give_no_link(html: str) -> None:
    assert _links(html) == []


def test_rel_tokens_are_lower_cased_and_nofollow_is_read_from_them() -> None:
    links = _links('<a rel=" NoFollow\tUGC " href="/x">x</a><a href="/y">y</a>')

    assert [(link.rel, link.nofollow) for link in links] == [
        (("nofollow", "ugc"), True),
        ((), False),
    ]


def test_rel_uses_ascii_case_and_whitespace_in_header_and_html_links() -> None:
    links = _links_with_headers(
        '<a href="/blocked" rel=" UGC\tÄBC\u00a0D\nNoFoLLoW  SPONSORED UGC ">Blocked</a>'
        '<a href="/plain" rel="NoFoLLoW\u00a0X">Plain</a>',
        (("Link", '</de>; REL="A\u212a\tAlTeRnAtE  NoFoLLoW \u0130"; hreflang="de"'),),
    )

    assert [
        (link.ordinal, link.declared_in, link.type, link.rel, link.nofollow, link.requests_target)
        for link in links
    ] == [
        (1, "http_header", "hreflang", ("a\u212a", "alternate", "nofollow", "\u0130"), True, True),
        (
            2,
            "body",
            "hyperlink",
            ("ugc", "Äbc\u00a0d", "nofollow", "sponsored", "ugc"),
            True,
            False,
        ),
        (3, "body", "hyperlink", ("nofollow\u00a0x",), False, True),
    ]


def test_references_that_are_not_http_or_https_are_ignored() -> None:
    links = _links('<a href="mailto:hi@site.test">Mail</a><a href="javascript:void(0)">Menu</a>')

    assert links == []


def test_a_malformed_reference_is_ignored() -> None:
    found = _found('<a href="http://[bad/x">Bad</a><a href="/ok">OK</a>')

    assert found == [("hyperlink", "http://site.test/ok")]


def test_links_are_read_from_the_decoded_document() -> None:
    body = '<a href="/й">x</a>'.encode("cp1251")

    links = page_links(body, "text/html; charset=windows-1251", SITE)

    assert [link.target for link in links] == ["http://site.test/%D0%B9"]


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("\\catalog", ["http://site.test/catalog"]),
        ("/a\\b?x\\y", ["http://site.test/a/b?x%5Cy"]),
        ("\\\\cdn.test\\i.png", ["http://cdn.test/i.png"]),
        ("///cdn.test/x", ["http://cdn.test/x"]),
        ("/\\cdn.test/x", ["http://cdn.test/x"]),
        ("http:\\\\cdn.test\\x", ["http://cdn.test/x"]),
        ("https:cdn.test/x", ["https://cdn.test/x"]),
        ("https:///cdn.test/x", ["https://cdn.test/x"]),
        ("http:p", ["http://site.test/p"]),
        ("http:", ["http://site.test/"]),
        ("&#11; /a&#9;/b&#10; &#1;", ["http://site.test/a/b"]),
        ("//", []),
        ("//?q", []),
        ("\\\\", []),
        ("https:", []),
    ],
)
def test_references_resolve_as_browsers_resolve_them(href: str, expected: list[str]) -> None:
    found = [link.target for link in _links(f'<a href="{href}">x</a>')]

    assert found == expected


@pytest.mark.parametrize(
    ("html", "charset", "expected"),
    [
        ('<a href="/s?q=й">', "windows-1251", "http://site.test/s?q=%E9"),
        ('<a href="/й?q=й#й">', "windows-1251", "http://site.test/%D0%B9?q=%E9"),
        ('<a href="/s?q=ж✓">', "windows-1251", "http://site.test/s?q=%E6&%2310003;"),
        ('<base href="/b/?q=й"><a href="">', "windows-1251", "http://site.test/b/?q=%E9"),
        ('<a href="/s?q=й">', "utf-8", "http://site.test/s?q=%D0%B9"),
        ('<a href="/s?q=й">', "utf-16le", "http://site.test/s?q=%D0%B9"),
    ],
)
def test_queries_are_encoded_in_the_page_encoding(html: str, charset: str, expected: str) -> None:
    body = html.encode(charset, "xmlcharrefreplace")

    links = page_links(body, f"text/html; charset={charset}", SITE)

    assert [link.target for link in links] == [expected]


_FRAGMENTS = st.sampled_from(
    [
        "<a href=",
        "<area href='",
        "<base href=",
        '<img src="/i" srcset="',
        "<link rel=",
        "<video>",
        "<audio>",
        "<source src=",
        "<track src=",
        "<object data=",
        "<meta charset=",
        "<!--",
        "<script>",
        "</",
        ">",
        '"',
        "'",
        " 1x, ",
        "(",
        ")",
        ",",
        "http://[",
        '<a href="http://[bad/x">',
        '<img srcset="http://[ 1x, //[::1 2x">',
        "//",
        "\\",
        "///",
        "http:\\\\",
        "https:",
        "?q=",
        "#",
        "&amp;",
        "&#11;",
        "\x00",
    ]
)
_MALFORMED_HTML = st.lists(_FRAGMENTS | st.text(max_size=8)).map("".join)
_ENCODINGS = st.sampled_from(["utf-8", "windows-1251", "shift_jis", "iso-2022-jp", "utf-16le"])
_BODIES = (
    st.binary()
    | _MALFORMED_HTML.map(lambda html: html.encode("utf-8", "surrogatepass"))
    | st.builds(lambda html, codec: html.encode(codec, "replace"), _MALFORMED_HTML, _ENCODINGS)
)
_CONTENT_TYPES = (
    st.none()
    | st.text()
    | st.text().map("text/html; charset={}".format)
    | _ENCODINGS.map("text/html; charset={}".format)
)


@given(_BODIES, _CONTENT_TYPES)
def test_the_link_extractor_accepts_any_bytes(body: bytes, content_type: str | None) -> None:
    links = page_links(body, content_type, SITE)

    assert isinstance(links, tuple)


_LOCATED_HTML = st.lists(
    _FRAGMENTS
    | st.sampled_from(["<noscript>", "</noscript>", "<footer>", '<img src="http://[" srcset="/s">'])
    | st.text(max_size=8)
).map("".join)


@given(_LOCATED_HTML)
def test_every_link_of_a_document_is_located_once(html: str) -> None:
    tree = parse_html(html)
    links = links_in_tree(
        tree,
        base=SITE,
        encoding="utf-8",
        is_internal=lambda url: True,
        strip_params=None,
        page_nofollow=False,
        follow_nofollow=False,
    )

    located = locate_links(tree, links, expected_total=len(links))

    assert list(located) == [link.ordinal for link in links]
    # Each Link is paired with the element that holds its reference.
    assert all(
        link.raw.strip()
        in (located[link.ordinal].element.attributes.get(link.attribute or "") or "")
        for link in links
    )


def test_deeply_nested_html_gives_its_links() -> None:
    depth = 100_000

    found = _found("<span>" * depth + '<a href="/after">x</a>' + "</span>" * depth)

    assert found == [("hyperlink", "http://site.test/after")]


@pytest.mark.parametrize(
    ("html", "found"),
    [
        ('<head><link rel="icon" href="/i.ico"></head>', [("misc", "http://site.test/i.ico")]),
        ('<head><noscript><link rel="icon" href="/i.ico"></noscript></head>', []),
        ('<head><noscript><link rel="canonical" href="/c"></noscript></head>', []),
        (
            '<head><noscript><meta http-equiv="refresh" content="0; url=/no-js"></noscript></head>',
            [],
        ),
        # The user's decision: a crawler without rendering finds every URL the raw HTML holds.
        (
            '<body><noscript><a href="/a">A</a><img src="/pixel.gif"></noscript></body>',
            [("hyperlink", "http://site.test/a"), ("image", "http://site.test/pixel.gif")],
        ),
        (
            '<a href="/1"></a><noscript><a href="/2"></a><link rel="icon" href="/i.ico">'
            '<img src="/3"></noscript><a href="/4"></a>',
            [
                ("hyperlink", "http://site.test/1"),
                ("hyperlink", "http://site.test/2"),
                ("image", "http://site.test/3"),
                ("hyperlink", "http://site.test/4"),
            ],
        ),
        (
            '<head><noscript><img src="/px.gif"></noscript><link rel="icon" href="/i.ico"></head>',
            [("image", "http://site.test/px.gif"), ("misc", "http://site.test/i.ico")],
        ),
        (
            '<head><noscript><base href="/other/"></noscript></head><a href="a"></a>',
            [("hyperlink", "http://site.test/a")],
        ),
        # A page's own template holds placeholders that scripts fill in (020-add-crawl-core D5).
        ('<template><a href="{{ url }}"></a></template>', []),
        # With scripting on, the content of a <script> is text.
        ('<script>"<noscript>"</script><a href="/x"></a>', [("hyperlink", "http://site.test/x")]),
        # The content of a <noscript> is text, so a comment there hides no end tag.
        (
            '<noscript><!-- </noscript> --><a href="/kept"></a>',
            [("hyperlink", "http://site.test/kept")],
        ),
        (
            '<noscript><a href="/a"></a><noscript></noscript><a href="/c"></a></noscript>',
            [("hyperlink", "http://site.test/a"), ("hyperlink", "http://site.test/c")],
        ),
        # A foreign <noscript>'s child elements give their Links once; its text is decoded markup.
        (
            '<svg><noscript><a href="/x"></a></noscript></svg>',
            [("hyperlink", "http://site.test/x")],
        ),
        (
            '<math display="block"><mi>E</mi><mo>=</mo><mi>m</mi><msup><mi>c</mi><mn>2</mn></msup>'
            '<noscript><a href="/formula">The formula</a></noscript></math>',
            [("hyperlink", "http://site.test/formula")],
        ),
        (
            '<svg viewBox="0 0 10 10"><noscript><link rel="canonical" href="/c"></noscript></svg>',
            [],
        ),
        # At an HTML integration point a <noscript> is HTML, and its text gives its Links once.
        (
            '<button><svg viewBox="0 0 24 24" aria-labelledby="t"><title id="t">Cart<noscript>'
            '<a href="/cart">Open the cart</a></noscript></title><path d="M7 18h10"/></svg>'
            "</button>",
            [("hyperlink", "http://site.test/cart")],
        ),
        (
            '<svg role="img" viewBox="0 0 100 50"><desc>Sales by month<noscript>'
            '<a href="/sales.csv">Download the data</a></noscript></desc>'
            '<rect width="40" height="50"/></svg>',
            [("hyperlink", "http://site.test/sales.csv")],
        ),
        (
            '<svg width="200" height="100"><foreignObject width="200" height="100"><div>'
            '<noscript><a href="/more">Read more</a></noscript></div></foreignObject></svg>',
            [("hyperlink", "http://site.test/more")],
        ),
        (
            '<p>The ratio <math><mi>&pi;<noscript><a href="/pi">pi</a></noscript></mi></math></p>',
            [("hyperlink", "http://site.test/pi")],
        ),
        (
            '<math><semantics><mi>x</mi><annotation-xml encoding="text/html"><noscript>'
            '<a href="/x">x</a></noscript></annotation-xml></semantics></math>',
            [("hyperlink", "http://site.test/x")],
        ),
        ('<svg><noscript>&lt;a href="/y"&gt;</noscript></svg>', []),
        ('<math><noscript>&lt;a href="/y"&gt;</noscript></math>', []),
        (
            '<NoScript class="a"><a href="/x"></a></NOSCRIPT >',
            [("hyperlink", "http://site.test/x")],
        ),
        ('<p></p><noscript><a href="/open">', [("hyperlink", "http://site.test/open")]),
        (
            '<template></noscript></template><a href="/t"></a>',
            [("hyperlink", "http://site.test/t")],
        ),
    ],
)
def test_noscript_hides_head_metadata_but_not_the_links_of_the_body(
    html: str, found: list[tuple[str, str]]
) -> None:
    assert _found(html) == found
