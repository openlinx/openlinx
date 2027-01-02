"""Check sitemap failures and keep file responses out of Page analysis."""

from pathlib import Path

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


def test_a_failed_sitemap_is_reported_and_skipped(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site({"/missing.xml": Status(404), "/sitemap.xml": Sitemap(["/a"]), "/a": Page(body="A")})
    )
    missing = site.url("/missing.xml")
    sibling = site.url("/sitemap.xml")

    done = run_cli("crawl", "--sitemap", missing, "--sitemap", sibling)

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert (result["state"], result["seed"], result["seed_count"]) == (
        "completed",
        site.url("/a"),
        1,
    )
    assert [(w["code"], w["details"]["url"]) for w in result["warnings"]] == [
        ("sitemap_failed", missing)
    ]
    assert query(
        Path(result["crawl_file"]),
        "SELECT url, discovered_via, fetch_state, status_code FROM urls ORDER BY id",
    ) == [
        (missing, "sitemap_input", "fetched", 404),
        (sibling, "sitemap_input", "fetched", 200),
        (site.url("/a"), "xml_sitemap", "fetched", 200),
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/missing.xml", "/sitemap.xml", "/a"]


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


def test_an_oversized_compressed_sitemap_stops_at_the_expansion_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/bomb.xml.gz": oversized_sitemap()}))
    url = site.url("/bomb.xml.gz")

    done = run_cli("crawl", "--sitemap", url)

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert (result["state"], result["seed_count"], result["pages"]) == ("completed", 0, 0)
    assert [(w["code"], w["details"]["url"]) for w in result["warnings"]] == [
        ("sitemap_too_large", url)
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/bomb.xml.gz"]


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


def test_the_first_listed_seed_can_fail_without_an_http_response(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    seed = f"http://127.0.0.1:{closed_port()}/dead"
    site = fixture_site(Site({"/map.txt": Bytes(seed.encode(), content_type="text/plain")}))

    failed = run_cli(
        "crawl", "--sitemap", site.url("/map.txt"), "--network-wait", "0", "--retries", "0"
    )

    assert failed.exit_code == 8, failed.stderr
    result = failed.json()
    assert (result["state"], result["stop_reason"], result["seed"]) == (
        "failed",
        "seed_unreachable",
        seed,
    )
    [error] = failed.errors()
    assert (error["code"], error["details"]["seed"]) == ("seed_unreachable", seed)
    assert query(Path(result["crawl_file"]), "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (site.url("/map.txt"), "fetched"),
        (seed, "error"),
    ]


def test_excluded_origins_do_not_hide_an_unreachable_sitemap_seed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    excluded = "http://127.0.0.1:81/logout"
    dead = f"http://127.0.0.1:{closed_port()}/dead"
    listed = Bytes(f"{excluded}\n{dead}\n".encode(), content_type="text/plain")
    site = fixture_site(Site({"/map.txt": listed}))

    failed = run_cli(
        "crawl",
        "--sitemap",
        site.url("/map.txt"),
        "--exclude",
        "/logout$",
        "--network-wait",
        "0",
        "--retries",
        "0",
    )

    assert failed.exit_code == 8, failed.stderr
    result = failed.json()
    assert (result["seed"], result["seed_count"]) == (excluded, 2)
    [error] = failed.errors()
    assert (error["code"], error["details"]["seed"]) == ("seed_unreachable", dead)
    assert query(Path(result["crawl_file"]), "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (site.url("/map.txt"), "fetched"),
        (excluded, "skipped"),
        (dead, "error"),
    ]
