"""Exercise foreground Sitemap mode from its first input through the saved Crawl."""

import gzip
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Site, Sitemap, SitemapIndex
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row, query
from tests.support.workspace import TempWorkspace


def test_urls_listed_in_a_sitemap_become_seeds(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site({"/sitemap.xml": Sitemap(["/a", "/b"]), "/a": Page(body="A"), "/b": Page(body="B")})
    )

    result = run_cli("crawl", "--sitemap", site.url("/sitemap.xml"))

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert (data["state"], data["crawl_mode"], data["seed"], data["seed_count"]) == (
        "completed",
        "sitemap",
        site.url("/a"),
        2,
    )
    file = Path(data["crawl_file"])
    assert crawl_row(file)["crawl_mode"] == "sitemap"
    assert query(file, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, site.url("/a")),
        (2, site.url("/b")),
    ]
    assert query(
        file,
        "SELECT url, crawl_depth, discovered_via, found_on_url_id, fetch_state "
        "FROM urls ORDER BY url",
    ) == [
        (site.url("/a"), 0, "xml_sitemap", None, "fetched"),
        (site.url("/b"), 0, "xml_sitemap", None, "fetched"),
        (site.url("/sitemap.xml"), 0, "sitemap_input", None, "fetched"),
    ]
    paths = [r.path for r in site.requests]
    assert paths[:2] == ["/robots.txt", "/sitemap.xml"]
    assert sorted(paths[2:]) == ["/a", "/b"]


def test_an_index_reads_gzip_and_xml_and_records_the_source_of_each_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    def compressed(path: str) -> Bytes | None:
        if path != "/s1.xml.gz":
            return None
        xml = f"<urlset><url><loc>{site.url('/a')}</loc></url></urlset>"
        return Bytes(gzip.compress(xml.encode()), content_type="application/gzip")

    site = fixture_site(
        Site(
            routes={
                "/sitemap_index.xml": SitemapIndex(["/s1.xml.gz", "/s2.xml"]),
                "/s2.xml": Sitemap(["/b"]),
                "/a": Page(body="A"),
                "/b": Page(body="B"),
            },
            resolve=compressed,
        )
    )
    index = site.url("/sitemap_index.xml")

    done = run_cli("crawl", "--sitemap", index)

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert (result["seed_count"], result["warnings"]) == (2, [])
    file = Path(result["crawl_file"])
    assert query(
        file,
        "SELECT u.url, u.discovered_via, p.url, u.fetch_state FROM urls u "
        "LEFT JOIN urls p ON p.id = u.found_on_url_id ORDER BY u.id",
    ) == [
        (index, "sitemap_input", None, "fetched"),
        (site.url("/s1.xml.gz"), "sitemap_index", index, "fetched"),
        (site.url("/s2.xml"), "sitemap_index", index, "fetched"),
        (site.url("/a"), "xml_sitemap", None, "fetched"),
        (site.url("/b"), "xml_sitemap", None, "fetched"),
    ]
    paths = [r.path for r in site.requests]
    assert paths[:4] == ["/robots.txt", "/sitemap_index.xml", "/s1.xml.gz", "/s2.xml"]
    assert sorted(paths[4:]) == ["/a", "/b"]


@pytest.mark.parametrize(
    ("other", "code"),
    [
        (("http://127.0.0.1/",), "mode_conflict"),
        (("--list", "missing.txt"), "mode_conflict"),
        (("--scope", "subfolder"), "option_conflict"),
        (("--detach",), "option_conflict"),
    ],
)
def test_sitemap_conflicts_are_rejected_before_opening_an_input(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    other: tuple[str, ...],
    code: str,
) -> None:
    site = fixture_site(Site({"/map": Sitemap([])}))

    result = run_cli("crawl", "--sitemap", site.url("/map"), *other)

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == [code]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []
    assert site.requests == ()


def test_an_index_reaches_the_limit_before_the_first_seed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/index.xml": SitemapIndex(["/child.xml"]),
                "/child.xml": Sitemap(["/a#top"]),
                "/a": Page(body="A"),
            }
        )
    )
    stopped = run_cli("crawl", "--sitemap", site.url("/index.xml"), "--max-urls", "1")

    assert stopped.exit_code == 0, stopped.stderr
    result = stopped.json()
    crawl_id = result["crawl_id"]
    file = Path(result["crawl_file"])
    folder = temp_workspace.home / ".openlinx" / "workspaces" / "127.0.0.1" / "crawls"
    assert file == folder / f"127.0.0.1-{crawl_id}.sqlite"
    assert (result["state"], result["stop_reason"]) == ("stopped", "max_urls")
    assert (result["seed"], result["seed_count"]) == (None, 0)
    assert query(file, "SELECT url FROM seeds") == []
    rows = "SELECT url, discovered_via, fetch_state FROM urls ORDER BY id"
    assert query(file, rows) == [
        (site.url("/index.xml"), "sitemap_input", "fetched"),
        (site.url("/child.xml"), "sitemap_index", "queued"),
    ]
    status = run_cli("status", "--crawl", crawl_id)
    assert status.exit_code == 0, status.stderr
    assert (status.json()["seed"], status.json()["seed_count"]) == (None, 0)

    resumed = run_cli("resume", "--crawl", crawl_id, "--max-urls", "3")

    assert resumed.exit_code == 0, resumed.stderr
    final = resumed.json()
    assert (final["crawl_id"], final["run"], final["state"]) == (crawl_id, 2, "completed")
    assert (final["seed"], final["seed_count"]) == (site.url("/a#top"), 1)
    assert query(file, "SELECT position, url FROM seeds") == [(1, site.url("/a#top"))]
    assert query(file, rows) == [
        (site.url("/index.xml"), "sitemap_input", "fetched"),
        (site.url("/child.xml"), "sitemap_index", "fetched"),
        (site.url("/a"), "xml_sitemap", "fetched"),
    ]
    for run in (stopped, resumed):
        [start] = [e["data"] for e in run.stderr_json_lines() if e.get("event") == "crawl_started"]
        assert start["seed_count"] == 0
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/index.xml",
        "/child.xml",
        "/a",
    ]


def test_no_file_yielded_a_seed(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/empty.xml": Sitemap([])}))

    done = run_cli("crawl", "--sitemap", site.url("/empty.xml"))

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert (result["state"], result["seed"], result["seed_count"]) == ("completed", None, 0)
    assert (result["pages"], result["warnings"]) == (0, [])
    file = Path(result["crawl_file"])
    assert query(file, "SELECT url FROM seeds") == []
    assert query(file, "SELECT url, discovered_via, fetch_state, is_internal FROM urls") == [
        (site.url("/empty.xml"), "sitemap_input", "fetched", 1)
    ]
    assert [r.path for r in site.requests] == ["/robots.txt", "/empty.xml"]

    summary = run_cli("summary", "--crawl", result["crawl_id"])
    assert summary.exit_code == 0, summary.stderr
    info = summary.json()["crawl"]
    assert (info["seeds"], info["seed_count"]) == ([], 0)
    again = run_cli("resume", "--crawl", result["crawl_id"])
    assert again.exit_code == 1, again.stderr
    assert [error["code"] for error in again.errors()] == ["crawl_completed"]


def test_index_files_that_list_each_other_are_read_once(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site({"/idx1.xml": SitemapIndex(["/idx2.xml"]), "/idx2.xml": SitemapIndex(["/idx1.xml"])})
    )

    done = run_cli("crawl", "--sitemap", site.url("/idx1.xml"))

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert (result["state"], result["seed_count"], result["warnings"]) == ("completed", 0, [])
    assert [r.path for r in site.requests] == ["/robots.txt", "/idx1.xml", "/idx2.xml"]


@pytest.mark.parametrize("invalid", ["relative.xml", "http://name:not-a-secret@127.0.0.1/map"])
def test_invalid_sitemap_urls_are_rejected_before_fetching_any_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite, invalid: str
) -> None:
    site = fixture_site(Site({"/good.xml": Sitemap([])}))

    rejected = run_cli("crawl", "--sitemap", site.url("/good.xml"), "--sitemap", invalid)

    assert rejected.exit_code == 2, rejected.stderr
    [error] = rejected.errors()
    assert error["code"] == "invalid_url"
    assert "--sitemap" in error["hint"]
    assert "--auth" not in error["hint"]
    assert b"not-a-secret" not in rejected.stderr
    assert list(temp_workspace.home.rglob("*.sqlite")) == []
    assert site.requests == ()
