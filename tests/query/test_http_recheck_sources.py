"""Verify how HTTP rechecks count direct source Pages and attribute their roles."""

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.query import QueryRequest, http_rechecks, pages
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Responses, Site, Status
from tests.support.crawling import crawl_result
from tests.support.workspace import TempWorkspace


def test_one_page_has_two_roles(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(
                    body='<link rel="canonical" href="/limit">'
                    '<a href="/limit">Limit</a><a href="/b">B</a>'
                ),
                "/b": Page(body='<link rel="canonical" href="/limit">'),
                "/limit": Status(429, headers=[("Retry-After", "0")]),
            }
        )
    )
    crawl = crawl_result(site.url("/a"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)

    targets = http_rechecks(request, fields="url,source_count,canonical_issue_count")
    sources = http_rechecks(request, site.url("/limit"), fields="source_url,role")

    assert sources.items == [
        {"source_url": site.url("/a"), "role": "canonical"},
        {"source_url": site.url("/a"), "role": "hyperlink"},
        {"source_url": site.url("/b"), "role": "canonical"},
    ]
    assert targets.items == [
        {"url": site.url("/limit"), "source_count": 2, "canonical_issue_count": 2}
    ]


def test_repeated_image_links_share_a_target(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(
                    body='<img srcset="/banner.png 2x"><video poster="/banner.png"></video>'
                    '<a href="/banner.png">Banner</a>'
                ),
                "/banner.png": Status(503),
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)

    sources = http_rechecks(request, site.url("/banner.png"), fields="role,rule_id")

    assert sources.total == 2
    assert sources.items == [
        {"role": "hyperlink", "rule_id": None},
        {"role": "image", "rule_id": "image-broken"},
    ]


def test_conflicting_declarations_do_not_identify_a_preferred_url(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(
                    body='<link rel="canonical" href="/busy"><link rel="canonical" href="/">'
                ),
                "/busy": Status(503),
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    assert pages(request, fields="address,canonical_count,canonical_url").items == [
        {"address": site.url("/"), "canonical_count": 2, "canonical_url": None}
    ]

    targets = http_rechecks(request, fields="url,source_count")
    sources = http_rechecks(request, site.url("/busy"))

    assert targets.items == [{"url": site.url("/busy"), "source_count": 0}]
    assert (sources.total, sources.items) == (0, [])


def test_only_direct_source_pages_count(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/s/": Page(
                    body='<link rel="canonical" href="/s/redirect">'
                    '<a href="/outside">Outside</a><a href="/s/guide.pdf">Guide</a>'
                ),
                "/outside": Status(503),
                "/s/redirect": Redirect("/s/end"),
                "/s/end": Status(503),
                "/s/guide.pdf": Page(
                    body="%PDF-1.7",
                    content_type="application/pdf",
                    headers=[("Link", '</s/pdf-end>; rel="canonical"')],
                ),
                "/s/pdf-end": Status(503),
            }
        )
    )
    crawl = crawl_result(site.url("/s/"), scope="subfolder", retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert crawl.summary.section_crawl
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    assert pages(request, fields="address,canonical_url").items == [
        {"address": site.url("/s/"), "canonical_url": site.url("/s/redirect")}
    ]

    targets = http_rechecks(request, fields="url,status_code,source_count")

    assert targets.items == [
        {"url": site.url("/outside"), "status_code": 503, "source_count": 1},
        {"url": site.url("/s/end"), "status_code": 503, "source_count": 0},
        {"url": site.url("/s/pdf-end"), "status_code": 503, "source_count": 0},
    ]
    outside = http_rechecks(request, site.url("/outside"), fields="source_url,role")
    assert outside.items == [{"source_url": site.url("/s/"), "role": "hyperlink"}]
    for path in ("/s/end", "/s/pdf-end"):
        sources = http_rechecks(request, site.url(path))
        assert (sources.total, sources.items) == (0, [])


def test_parameter_removal_changes_source_roles_with_an_identical_summary(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    ok = Page(body="<p>OK</p>")
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/t">T</a><a href="/a">A</a><a href="/b">B</a>'),
                "/a": Page(body='<link rel="canonical" href="/t?x=page"><img src="/t?x=photo">'),
                "/b": Page(body='<link rel="canonical" href="/t?y=page"><img src="/t?y=photo">'),
                # Routes ignore the query. Each Crawl reaches /t first, then its variants.
                # The last 200 repeats for the extra variants in the unstripped Crawl.
                "/t": Responses([Status(503), ok, ok] * 3),
            }
        )
    )

    def run(strip_params: list[str]) -> QueryRequest:
        crawl = crawl_result(
            site.url("/"),
            strip_params=strip_params,
            retries=0,
            concurrency=1,
            rate=100,
            pages=InProcessExecutor,
        )
        assert crawl.summary.state == "completed"
        return QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)

    stripped_x = run(["x"])
    stripped_y = run(["y"])
    unstripped = run([])

    for request, source in ((stripped_x, "/a"), (stripped_y, "/b")):
        targets = http_rechecks(request, fields="source_count,image_broken,canonical_issue_count")
        sources = http_rechecks(request, site.url("/t"), fields="source_url,role")

        assert targets.items == [
            {"source_count": 2, "image_broken": True, "canonical_issue_count": 1}
        ]
        assert sources.items == [
            {"source_url": site.url("/"), "role": "hyperlink"},
            {"source_url": site.url(source), "role": "canonical"},
            {"source_url": site.url(source), "role": "image"},
        ]

    assert http_rechecks(unstripped, fields="url,status_code").items == [
        {"url": site.url("/t"), "status_code": 503}
    ]
    variants = pages(unstripped, fields="address,status_code", where="address contains '/t?'")
    assert variants.items == [
        {"address": site.url("/t?x=page"), "status_code": 200},
        {"address": site.url("/t?x=photo"), "status_code": 200},
        {"address": site.url("/t?y=page"), "status_code": 200},
        {"address": site.url("/t?y=photo"), "status_code": 200},
    ]
