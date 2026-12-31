"""Check Seed order separately from the request and provenance of a sitemap file."""

from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Redirect, Site, Sitemap, SitemapIndex
from tests.support.cli import run_cli
from tests.support.crawls import query
from tests.support.network import closed_port
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("/set", "/both", ("/both#first", "/a", "/b")),
        ("/both", "/set", ("/b", "/both#first", "/a")),
    ],
)
def test_a_sitemap_input_is_also_a_listed_seed(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    first: str,
    second: str,
    expected: tuple[str, ...],
) -> None:
    site = fixture_site(
        Site(
            {
                "/set": Sitemap(["/both#first", "/a"]),
                "/both": Sitemap(["/b"]),
                "/a": Page(body="A"),
                "/b": Page(body="B"),
            }
        )
    )

    done = run_cli("crawl", "--sitemap", site.url(first), "--sitemap", site.url(second))

    assert done.exit_code == 0, done.stderr
    result = done.json()
    file = Path(result["crawl_file"])
    assert query(file, "SELECT position, url FROM seeds ORDER BY position") == [
        (i, site.url(path)) for i, path in enumerate(expected, 1)
    ]
    assert (result["state"], result["seed_count"], result["seed"]) == (
        "completed",
        3,
        site.url(expected[0]),
    )
    assert query(
        file,
        "SELECT discovered_via, crawl_depth, found_on_url_id, status_code, parsed "
        "FROM urls WHERE url = ?",
        (site.url("/both"),),
    ) == [("sitemap_input", 0, None, 200, 0)]
    assert query(file, "SELECT address FROM pages ORDER BY address") == [
        (site.url("/a"),),
        (site.url("/b"),),
    ]
    paths = [r.path for r in site.requests if r.path != "/robots.txt"]
    assert paths[:2] == [first, second]
    assert sorted(paths[2:]) == ["/a", "/b"]


@pytest.mark.parametrize(("first", "second"), [("/set", "/index"), ("/index", "/set")])
def test_an_index_and_a_url_set_name_the_same_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite, first: str, second: str
) -> None:
    site = fixture_site(
        Site(
            {
                "/set": Sitemap(["/both#first", "/a"]),
                "/index": SitemapIndex(["/both"]),
                "/both": Sitemap(["/both#again", "/b"]),
                "/a": Page(body="A"),
                "/b": Page(body="B"),
            }
        )
    )
    stopped = run_cli(
        "crawl", "--sitemap", site.url(first), "--sitemap", site.url(second), "--max-urls", "2"
    )

    assert stopped.exit_code == 0, stopped.stderr
    result = stopped.json()
    crawl_id = result["crawl_id"]
    file = Path(result["crawl_file"])
    assert (result["state"], result["stop_reason"], result["seed_count"]) == (
        "stopped",
        "max_urls",
        2,
    )
    seeds = "SELECT position, url FROM seeds ORDER BY position"
    earlier = [(1, site.url("/both#first")), (2, site.url("/a"))]
    assert query(file, seeds) == earlier
    child = (
        "SELECT u.discovered_via, u.crawl_depth, p.url, u.fetch_state, u.attempt_count "
        "FROM urls u LEFT JOIN urls p ON p.id = u.found_on_url_id WHERE u.url = ?"
    )
    assert query(file, child, (site.url("/both"),)) == [
        ("sitemap_index", 1, site.url("/index"), "queued", 0)
    ]
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [first, second]

    resumed = run_cli("resume", "--crawl", crawl_id, "--max-urls", "5")

    assert resumed.exit_code == 0, resumed.stderr
    final = resumed.json()
    assert (final["crawl_id"], final["run"], final["state"]) == (crawl_id, 2, "completed")
    assert (final["seed_count"], final["seed"]) == (3, site.url("/both#first"))
    assert query(file, seeds) == [*earlier, (3, site.url("/b"))]
    assert query(file, child, (site.url("/both"),)) == [
        ("sitemap_index", 1, site.url("/index"), "fetched", 1)
    ]
    assert query(file, "SELECT address FROM pages ORDER BY address") == [
        (site.url("/a"),),
        (site.url("/b"),),
    ]
    paths = [r.path for r in site.requests if r.path != "/robots.txt"]
    assert paths[:3] == [first, second, "/both"]
    assert sorted(paths[3:]) == ["/a", "/b"]


@pytest.mark.parametrize("resume", [False, True])
def test_a_file_listing_itself_cannot_answer_for_an_unreachable_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite, resume: bool
) -> None:
    dead = f"http://127.0.0.1:{closed_port()}/dead"

    def text(path: str) -> Bytes | None:
        if path == "/next":
            body = f"{site.url('/self?sku=2')}\n{dead}\n"
            return Bytes(body.encode(), content_type="text/plain")
        return None

    site = fixture_site(Site({"/self": Sitemap(["/self?sku=1#first"])}, resolve=text))
    first = site.url("/self?sku=1#first")
    result = run_cli(
        "crawl",
        "--sitemap",
        site.url("/self"),
        "--sitemap",
        site.url("/next"),
        "--strip-params",
        "sku",
        "--network-wait",
        "0",
        "--retries",
        "0",
        "--max-urls",
        "1" if resume else "3",
    )
    if resume:
        assert result.exit_code == 0, result.stderr
        stopped = result.json()
        assert (stopped["stop_reason"], stopped["seed"], stopped["seed_count"]) == (
            "max_urls",
            first,
            1,
        )
        result = run_cli("resume", "--crawl", stopped["crawl_id"], "--max-urls", "3")

    assert result.exit_code == 8, result.stderr
    data = result.json()
    assert (data["seed"], data["seed_count"]) == (first, 2)
    [error] = result.errors()
    assert (error["code"], error["details"]["seed"]) == ("seed_unreachable", dead)
    assert query(Path(data["crawl_file"]), "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (site.url("/self"), "fetched"),
        (site.url("/next"), "fetched"),
        (dead, "error"),
    ]
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/self", "/next"]


@pytest.mark.parametrize(
    ("inputs", "limit"),
    [
        (("/index", "/r", "/set"), 5),
        (("/r", "/index", "/set"), 5),
        (("/set", "/index", "/r"), 5),
        (("/index", "/r", "/set"), 2),
        (("/set", "/index", "/r"), 3),
    ],
)
def test_a_redirect_to_a_listed_child_file_does_not_hide_its_contents(
    temp_workspace: TempWorkspace, fixture_site: StartSite, inputs: tuple[str, ...], limit: int
) -> None:
    site = fixture_site(
        Site(
            {
                "/set": Sitemap(["/both#first"]),
                "/index": SitemapIndex(["/both"]),
                "/r": Redirect("/both"),
                "/both": Sitemap(["/both#again", "/b"]),
                "/b": Page(body="B"),
            }
        )
    )
    options = [arg for path in inputs for arg in ("--sitemap", site.url(path))]
    result = run_cli("crawl", *options, "--max-urls", str(limit))

    assert result.exit_code == 0, result.stderr
    if limit < 5:
        stopped = result.json()
        assert (stopped["state"], stopped["stop_reason"]) == ("stopped", "max_urls")
        assert [r.path for r in site.requests if r.path != "/robots.txt"] == list(inputs[:limit])
        assert stopped["seed_count"] == (1 if limit == 3 else 0)
        result = run_cli("resume", "--crawl", stopped["crawl_id"], "--max-urls", "5")
        assert result.exit_code == 0, result.stderr
        assert result.json()["crawl_id"] == stopped["crawl_id"]
    data = result.json()
    assert (data["state"], data["warnings"]) == ("completed", [])
    file = Path(data["crawl_file"])
    assert query(file, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, site.url("/both#first")),
        (2, site.url("/b")),
    ]
    assert query(file, "SELECT address FROM pages") == [(site.url("/b"),)]
    assert query(
        file,
        "SELECT t.url, t.parsed, t.attempt_count, t.crawl_depth, t.discovered_via "
        "FROM urls r JOIN urls t "
        "ON t.id = r.redirect_url_id WHERE r.url = ?",
        (site.url("/r"),),
    ) == [(site.url("/both"), 0, 1, 0, "redirect")]
    assert query(file, "SELECT name FROM sqlite_master WHERE name = '_sitemap_overlaps'") == []
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [*inputs, "/both", "/b"]


def test_a_redirected_file_can_list_itself_as_a_seed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/start": Redirect("/file"),
                "/file": Sitemap(["/file#first", "/b"]),
                "/b": Page(body="B"),
            }
        )
    )

    result = run_cli("crawl", "--sitemap", site.url("/start"), "--max-urls", "3")

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert (data["state"], data["seed_count"], data["pages"]) == ("completed", 2, 1)
    file = Path(data["crawl_file"])
    assert query(file, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/file#first"),),
        (site.url("/b"),),
    ]
    assert query(
        file,
        "SELECT u.discovered_via, p.url, u.attempt_count, u.parsed "
        "FROM urls u JOIN urls p ON p.id = u.found_on_url_id WHERE u.url = ?",
        (site.url("/file"),),
    ) == [("redirect", site.url("/start"), 1, 0)]
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/start", "/file", "/b"]
