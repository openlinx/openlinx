"""Check sitemap failures and keep file responses out of Page analysis."""

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import (
    Bytes,
    Page,
    Site,
    Sitemap,
    Status,
    oversized_sitemap,
)
from tests.support.cli import run_cli
from tests.support.crawls import query
from tests.support.input_crawls import pending_sitemaps
from tests.support.network import closed_port
from tests.support.workspace import TempWorkspace


def test_failed_files_leave_their_sibling_available(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/missing": Status(404),
                "/broken": Bytes(b"<urlset><url><loc>http://invalid.test/a</loc></url>"),
                "/error": Bytes(b"Temporarily unavailable", content_type="text/plain"),
                "/good": Sitemap(["/b"]),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace,
        site.url("/a"),
        site.url("/missing"),
        site.url("/broken"),
        site.url("/error"),
        site.url("/good"),
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert result["state"] == "completed"
    assert [(w["code"], w["details"]["url"]) for w in result["warnings"]] == [
        ("sitemap_failed", site.url("/missing")),
        ("sitemap_failed", site.url("/broken")),
        ("sitemap_failed", site.url("/error")),
    ]
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/b"),),
    ]
    assert [r.path for r in site.requests].count("/b") == 1


def test_an_oversized_sitemap_does_not_replace_the_seeds_already_found(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/bomb": oversized_sitemap(), "/a": Page(body="<p>A</p>")}))
    crawl = pending_sitemaps(temp_workspace, site.url("/a"), site.url("/bomb"))

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert [(w["code"], w["details"]["url"]) for w in result["warnings"]] == [
        ("sitemap_too_large", site.url("/bomb")),
    ]
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [(site.url("/a"),)]
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/bomb", "/a"]


def test_an_unanswered_sitemap_is_not_a_failed_seed_request(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/reset": Bytes(b"", reset_before_headers=True),
                "/good": Sitemap(["/b"]),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace,
        site.url("/a"),
        site.url("/reset"),
        site.url("/good"),
        retries=0,
        network_wait=0,
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert result["state"] == "completed"
    assert [w["code"] for w in result["warnings"]] == ["sitemap_failed"]
    assert query(crawl.path, "SELECT url, fetch_state FROM urls ORDER BY url") == [
        (site.url("/a"), "fetched"),
        (site.url("/b"), "fetched"),
        (site.url("/good"), "fetched"),
        (site.url("/reset"), "error"),
    ]


def test_an_unreachable_file_origin_does_not_decide_the_final_seed_origins(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/map": Sitemap(["/good"]), "/good": Page(body="<p>OK</p>")}))
    dead = f"http://127.0.0.1:{closed_port()}"
    crawl = pending_sitemaps(
        temp_workspace,
        dead + "/seed",
        dead + "/map",
        site.url("/map"),
        concurrency=1,
        retries=0,
        network_wait=0,
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert result["state"] == "completed"
    assert [w["code"] for w in result["warnings"]] == ["sitemap_failed"]
    assert query(crawl.path, "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (dead + "/seed", "error"),
        (dead + "/map", "error"),
        (site.url("/map"), "fetched"),
        (site.url("/good"), "fetched"),
    ]


def test_sitemap_bodies_are_never_passed_to_html_extraction(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    def mislabeled(path: str) -> Bytes | None:
        if path != "/list":
            return None
        return Bytes(
            site.url("/b").encode() + b"\n",
            content_type="text/html",
            headers=(("Link", "</unlisted>; rel=canonical"),),
        )

    site = fixture_site(
        Site(
            routes={
                "/a": Page(body="A"),
                "/b": Page(body="B"),
                "/not-a-map": Page(body='<a href="/unlisted">down</a>'),
            },
            resolve=mislabeled,
        )
    )
    crawl = pending_sitemaps(
        temp_workspace, site.url("/a"), site.url("/list"), site.url("/not-a-map")
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert [w["code"] for w in result["warnings"]] == ["sitemap_failed"]
    assert query(crawl.path, "SELECT url, status_code, parsed FROM urls ORDER BY url") == [
        (site.url("/a"), 200, 1),
        (site.url("/b"), 200, 1),
        (site.url("/list"), 200, 0),
        (site.url("/not-a-map"), 200, 0),
    ]
    assert query(crawl.path, "SELECT address FROM pages ORDER BY address") == [
        (site.url("/a"),),
        (site.url("/b"),),
    ]
