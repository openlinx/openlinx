"""Check the effective depth in the Store and the requests for Links and Resources."""

import json
from pathlib import Path

from openlinx.naming import SETTINGS_FILE_NAME
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Site, Sitemap
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row, query
from tests.support.workspace import TempWorkspace


def test_a_list_requests_only_the_listed_urls_and_resources_by_default(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body='<a href="/c">C</a><img src="/logo.png">'),
                "/c": Page(body="C"),
                "/logo.png": Bytes(b"image", content_type="image/png"),
            }
        )
    )
    path = temp_workspace.root / "urls.txt"
    path.write_text(site.url("/a"))

    result = run_cli("crawl", "--list", str(path))

    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    assert json.loads(crawl_row(file)["config"])["crawl"]["max_depth"] == 0
    assert query(file, "SELECT url, fetch_state, skip_reason FROM urls ORDER BY url") == [
        (site.url("/a"), "fetched", None),
        (site.url("/c"), "skipped", "max_depth"),
        (site.url("/logo.png"), "fetched", None),
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/a", "/logo.png"]


SITEMAP_WITH_LINK = Site(
    {
        "/sitemap.xml": Sitemap(["/a"]),
        "/a": Page(body='<a href="/c">C</a>'),
        "/c": Page(body="C"),
    }
)


def test_a_sitemap_requests_only_the_listed_urls_by_default(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(SITEMAP_WITH_LINK)

    result = run_cli("crawl", "--sitemap", site.url("/sitemap.xml"))

    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    assert json.loads(crawl_row(file)["config"])["crawl"]["max_depth"] == 0
    assert query(file, "SELECT url, fetch_state, skip_reason FROM urls ORDER BY url") == [
        (site.url("/a"), "fetched", None),
        (site.url("/c"), "skipped", "max_depth"),
        (site.url("/sitemap.xml"), "fetched", None),
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/sitemap.xml", "/a"]


def test_sitemap_mode_honours_an_explicit_workspace_depth(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(SITEMAP_WITH_LINK)
    (temp_workspace.root / SETTINGS_FILE_NAME).write_text("[crawl]\nmax_depth = 1\n")

    result = run_cli("crawl", "--sitemap", site.url("/sitemap.xml"))

    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    assert json.loads(crawl_row(file)["config"])["crawl"]["max_depth"] == 1
    assert query(file, "SELECT url, crawl_depth, fetch_state FROM urls ORDER BY url") == [
        (site.url("/a"), 0, "fetched"),
        (site.url("/c"), 1, "fetched"),
        (site.url("/sitemap.xml"), 0, "fetched"),
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/sitemap.xml", "/a", "/c"]


def test_a_list_depth_can_be_raised(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/a": Page(body='<a href="/c">C</a>'), "/c": Page(body="C")}))
    path = temp_workspace.root / "urls.txt"
    path.write_text(site.url("/a"))

    result = run_cli("crawl", "--list", str(path), "--max-depth", "1")

    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    assert json.loads(crawl_row(file)["config"])["crawl"]["max_depth"] == 1
    assert query(file, "SELECT url, crawl_depth, fetch_state FROM urls ORDER BY url") == [
        (site.url("/a"), 0, "fetched"),
        (site.url("/c"), 1, "fetched"),
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/a", "/c"]


def test_an_explicit_zero_overrides_the_workspace_depth(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body='<a href="/c">C</a>'), "/c": Page(body="C")}))
    (temp_workspace.root / SETTINGS_FILE_NAME).write_text("[crawl]\nmax_depth = 1\n")

    result = run_cli("crawl", "--list", "-", "--max-depth", "0", input=site.url("/a"))

    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    assert json.loads(crawl_row(file)["config"])["crawl"]["max_depth"] == 0
    assert query(file, "SELECT url, fetch_state, skip_reason FROM urls ORDER BY url") == [
        (site.url("/a"), "fetched", None),
        (site.url("/c"), "skipped", "max_depth"),
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/a"]
