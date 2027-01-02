"""Check robots.txt warnings for Seeds in List and Sitemap Crawls."""

from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Redirect, Responses, Robots, Site, Sitemap
from tests.support.cli import run_cli
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize("mode", ["list", "sitemap"])
def test_only_blocked_seeds_and_their_redirect_targets_are_reported(
    temp_workspace: TempWorkspace, fixture_site: StartSite, mode: str
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /private/\n"),
                "/map": Sitemap(["/start", "/private/seed", "/jump"]),
                "/start": Page(body='<a href="/private/link">Link</a>'),
                "/jump": Redirect("/private/end"),
            }
        )
    )
    if mode == "list":
        seeds = f"{site.url('/start')}\n{site.url('/private/seed')}\n{site.url('/jump')}\n"
        result = run_cli("crawl", "--list", "-", "--max-depth", "1", input=seeds)
    else:
        result = run_cli("crawl", "--sitemap", site.url("/map"), "--max-depth", "1")

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert query(
        Path(data["crawl_file"]),
        "SELECT url FROM urls WHERE skip_reason = 'blocked_by_robots_txt' ORDER BY url",
    ) == [(site.url("/private/end"),), (site.url("/private/link"),), (site.url("/private/seed"),)]
    assert not any(request.path.startswith("/private/") for request in site.requests)
    assert sorted(
        (warning["details"]["seed"], "--ignore-robots" in warning["hint"])
        for warning in data["warnings"]
        if warning["code"] == "seed_blocked_by_robots_txt"
    ) == [(site.url("/private/end"), True), (site.url("/private/seed"), True)]


@pytest.mark.parametrize(
    ("first", "second"), [("/set", "/private/both"), ("/private/both", "/set")]
)
def test_a_blocked_sitemap_is_reported_as_a_seed_only_when_listed(
    temp_workspace: TempWorkspace, fixture_site: StartSite, first: str, second: str
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /private/\n"),
                "/set": Sitemap(["/private/both#first", "/ok"]),
                "/later": Sitemap([]),
                "/ok": Page(body="OK"),
            }
        )
    )
    stopped = run_cli(
        "crawl",
        "--sitemap",
        site.url(first),
        "--sitemap",
        site.url(second),
        "--sitemap",
        site.url("/private/file"),
        "--sitemap",
        site.url("/later"),
        "--max-urls",
        "1",
    )
    assert stopped.exit_code == 0, stopped.stderr
    data = stopped.json()
    assert data["stop_reason"] == "max_urls"
    assert query(Path(data["crawl_file"]), "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/private/both#first"),),
        (site.url("/ok"),),
    ]

    assert "/later" not in [request.path for request in site.requests]
    resumed = run_cli("resume", "--crawl", data["crawl_id"], "--max-urls", "3")

    assert resumed.exit_code == 0, resumed.stderr
    assert resumed.json()["state"] == "completed"
    assert not any(request.path.startswith("/private/") for request in site.requests)
    for result in (stopped, resumed):
        assert [
            warning["details"]["seed"]
            for warning in result.json()["warnings"]
            if warning["code"] == "seed_blocked_by_robots_txt"
        ] == [site.url("/private/both")]


def test_a_recovered_sitemap_can_promote_a_blocked_link_to_a_seed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /private/\n"),
                "/later": Responses(
                    [Bytes(b"", reset_before_headers=True), Sitemap(["/private/x"])]
                ),
                "/map": Sitemap(["/a"]),
                "/a": Page(body='<a href="/private/x">X</a><a href="/b">B</a>'),
                "/b": Page(body="OK"),
            }
        )
    )
    stopped = run_cli(
        "crawl",
        "--sitemap",
        site.url("/later"),
        "--sitemap",
        site.url("/map"),
        "--max-urls",
        "3",
        "--max-depth",
        "1",
        "--retries",
        "0",
        "--concurrency",
        "1",
    )
    assert stopped.exit_code == 0, stopped.stderr
    data = stopped.json()
    assert data["stop_reason"] == "max_urls"
    seed = site.url("/private/x")
    file = Path(data["crawl_file"])
    assert query(file, "SELECT discovered_via, skip_reason FROM urls WHERE url = ?", (seed,)) == [
        ("hyperlink", "blocked_by_robots_txt")
    ]
    assert "seed_blocked_by_robots_txt" not in [w["code"] for w in data["warnings"]]

    resumed = run_cli("resume", "--crawl", data["crawl_id"], "--max-urls", "5")

    assert resumed.exit_code == 0, resumed.stderr
    assert resumed.json()["state"] == "completed"
    assert query(file, "SELECT url FROM seeds ORDER BY position") == [(site.url("/a"),), (seed,)]
    assert "/private/x" not in [request.path for request in site.requests]
    assert [
        warning["details"]["seed"]
        for warning in resumed.json()["warnings"]
        if warning["code"] == "seed_blocked_by_robots_txt"
    ] == [seed]


@pytest.mark.parametrize("mode", ["list", "sitemap"])
def test_ignoring_robots_requests_a_disallowed_seed_without_the_warning(
    temp_workspace: TempWorkspace, fixture_site: StartSite, mode: str
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /private\n"),
                "/map": Sitemap(["/private"]),
                "/private": Page(body="OK"),
            }
        )
    )
    seed = site.url("/private")
    if mode == "list":
        result = run_cli("crawl", "--list", "-", "--ignore-robots", input=seed)
    else:
        result = run_cli("crawl", "--sitemap", site.url("/map"), "--ignore-robots")

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert query(
        Path(data["crawl_file"]),
        "SELECT fetch_state, blocked_by_robots_txt FROM urls WHERE url = ?",
        (seed,),
    ) == [("fetched", 1)]
    assert [r.path for r in site.requests].count("/private") == 1
    assert "seed_blocked_by_robots_txt" not in [w["code"] for w in data["warnings"]]
