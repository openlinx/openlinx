"""Verify stored Links match discovered Links."""

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_discovered_urls_are_the_stored_link_targets(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/links": Page(
                    body='<a href="/a">a</a><a href="/b" rel="nofollow">b</a><img src="/i.png">'
                ),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
                "/i.png": Page(body="PNG", content_type="image/png"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/links")).crawl_file

    targets = [server.url("/a"), server.url("/b"), server.url("/i.png")]
    assert sorted(url for (url,) in query(crawl_file, "SELECT url FROM urls")) == sorted(
        [server.url("/links"), *targets]
    )
    assert query(
        crawl_file,
        "SELECT target.url FROM links JOIN urls AS target ON target.id = links.target_url_id"
        " ORDER BY links.ordinal",
    ) == [(target,) for target in targets]


def test_a_pdf_stores_the_links_of_its_headers(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/guide.pdf": Page(
                    body="%PDF-1.7",
                    content_type="application/pdf",
                    headers=(
                        (
                            "Link",
                            '</guide>; rel="canonical", </de/guide.pdf>; rel="alternate"; '
                            'hreflang="de"',
                        ),
                    ),
                ),
                "/guide": Page(body="<p>Guide</p>"),
                "/de/guide.pdf": Page(body="%PDF-1.7", content_type="application/pdf"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/guide.pdf")).crawl_file

    assert query(
        crawl_file,
        "SELECT target.url, links.type, links.declared_in, links.hreflang FROM links"
        " JOIN urls AS source ON source.id = links.source_url_id"
        " JOIN urls AS target ON target.id = links.target_url_id WHERE source.url = ?"
        " ORDER BY links.ordinal",
        [server.url("/guide.pdf")],
    ) == [
        (server.url("/guide"), "canonical", "http_header", None),
        (server.url("/de/guide.pdf"), "hreflang", "http_header", "de"),
    ]


def test_rel_tokens_and_nofollow_are_preserved_in_stored_links(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body=(
                        '<a href="/blocked" rel=" UGC\tÄBC\u00a0D\nNoFoLLoW  SPONSORED UGC ">'
                        'Blocked</a><a href="/plain" rel="NoFoLLoW\u00a0X">Plain</a>'
                    ),
                    content_type="text/html; charset=utf-8",
                    headers=(("Link", '</de>; REL="Aé\tAlTeRnAtE  NoFoLLoW"; hreflang="de"'),),
                ),
                "/de": Page(body="<p>Deutsch</p>"),
                "/blocked": Page(body="<p>Blocked</p>"),
                "/plain": Page(body="<p>Plain</p>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/"), pages=InProcessExecutor).crawl_file

    # The fixture sends é as UTF-8 bytes C3 A9. The Fetcher reads header bytes as Latin-1.
    assert query(
        crawl_file,
        "SELECT links.ordinal, target.url, links.type, links.declared_in, links.rel,"
        " links.rel_nofollow, links.rel_ugc, links.rel_sponsored, links.followed,"
        " links.hreflang, target.fetch_state, target.skip_reason FROM links"
        " JOIN urls AS source ON source.id = links.source_url_id"
        " JOIN urls AS target ON target.id = links.target_url_id WHERE source.url = ?"
        " ORDER BY links.ordinal",
        [server.url("/")],
    ) == [
        (
            1,
            server.url("/de"),
            "hreflang",
            "http_header",
            "a\xc3\xa9 alternate nofollow",
            1,
            0,
            0,
            1,
            "de",
            "fetched",
            None,
        ),
        (
            2,
            server.url("/blocked"),
            "hyperlink",
            "body",
            "ugc Äbc\u00a0d nofollow sponsored ugc",
            1,
            1,
            1,
            0,
            None,
            "skipped",
            "nofollow",
        ),
        (
            3,
            server.url("/plain"),
            "hyperlink",
            "body",
            "nofollow\u00a0x",
            0,
            0,
            0,
            1,
            None,
            "fetched",
            None,
        ),
    ]
    assert sorted(
        request.path for request in server.requests if request.path in {"/de", "/blocked", "/plain"}
    ) == ["/de", "/plain"]
