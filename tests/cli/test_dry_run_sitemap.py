"""Check the Sitemap preview's URL limit against actual file requests and listed Seeds."""

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Redirect, Site, Sitemap, SitemapIndex, Status
from tests.support.cli import run_cli
from tests.support.preview_diagnostics import assert_above_limit, assert_incomplete
from tests.support.workspace import TempWorkspace


def test_a_sitemap_url_also_listed_as_a_seed_costs_one_place(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/start": Redirect("/index"),
                "/index": SitemapIndex(["/child"]),
                "/child": Sitemap(["/child", "/a", "/a#again"]),
            }
        )
    )
    args = ("crawl", "--sitemap", site.url("/start"), "--dry-run", "--max-urls")

    short = run_cli(*args, "3")

    assert short.exit_code == 0, short.stderr
    estimate = short.json()["estimate"]
    assert estimate["urls"] == 2
    assert estimate["urls_listed"] == 3
    assert estimate["basis"] == "sitemaps"
    assert estimate["confidence"] == "high"
    assert estimate["sitemaps_read"] == 2
    assert estimate["sitemaps_failed"] == 0
    warnings = short.json()["warnings"]
    assert [w["code"] for w in warnings] == ["estimate_exceeds_max_urls"]
    assert warnings[0]["details"] == {"urls": 4, "max_urls": 3}
    assert_above_limit(warnings[0]["message"], 4, 3)
    expected = ["/robots.txt", "/start", "/index", "/child"]
    assert [r.path for r in site.requests] == expected

    equal = run_cli(*args, "4")

    assert equal.exit_code == 0, equal.stderr
    assert equal.json()["estimate"] == estimate
    assert equal.json()["warnings"] == []
    assert [r.path for r in site.requests] == expected * 2


def test_a_failed_file_still_spends_a_place_in_an_incomplete_inventory(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/missing": Status(404),
                "/set": Sitemap(["/robots.txt", "/outside", "/a?sku=1", "/a?sku=2"]),
            }
        )
    )

    reply = run_cli(
        "crawl",
        "--sitemap",
        site.url("/missing"),
        "--sitemap",
        site.url("/set"),
        "--sitemap",
        site.url("/set#again"),
        "--include",
        "/a$",
        "--strip-params",
        "sku",
        "--max-urls",
        "4",
        "--dry-run",
    )

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    estimate = result["estimate"]
    assert estimate["urls_listed"] == 4
    assert estimate["urls"] == 3
    assert estimate["basis"] == "sitemaps"
    assert estimate["sitemaps_read"] == estimate["sitemaps_failed"] == 1
    assert estimate["confidence"] == "low"
    assert_incomplete(estimate["explanation"])
    assert [w["code"] for w in result["warnings"]] == ["estimate_exceeds_max_urls"]
    assert result["warnings"][0]["details"] == {"urls": 5, "max_urls": 4}
    assert [r.path for r in site.requests] == ["/robots.txt", "/missing", "/set"]


def test_the_file_limit_keeps_known_urls_and_marks_the_inventory_incomplete(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    paths = [f"/child{i}" for i in range(50)]
    site = fixture_site(
        Site(
            {
                "/index": SitemapIndex(paths),
                **{path: Sitemap(["/same"]) for path in paths},
            }
        )
    )

    reply = run_cli("crawl", "--sitemap", site.url("/index"), "--max-urls", "50", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    estimate = result["estimate"]
    assert estimate["sitemaps_read"] == 50
    assert estimate["sitemaps_failed"] == 0
    assert estimate["urls_listed"] == 49
    assert estimate["urls"] == 1
    assert estimate["confidence"] == "low"
    assert_incomplete(estimate["explanation"])
    assert [w["code"] for w in result["warnings"]] == ["estimate_exceeds_max_urls"]
    assert result["warnings"][0]["details"] == {"urls": 51, "max_urls": 50}
    assert [r.path for r in site.requests] == ["/robots.txt", "/index", *paths[:49]]


@pytest.mark.parametrize(("first", "second"), [("/start", "/middle"), ("/middle", "/start")])
def test_an_independent_sitemap_keeps_its_own_redirect_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite, first: str, second: str
) -> None:
    site = fixture_site(
        Site(
            {
                "/start": Redirect("/middle"),
                "/middle": Redirect("/set"),
                "/set": Sitemap(["/a", "/b"]),
            }
        )
    )
    reply = run_cli(
        "crawl",
        "--sitemap",
        site.url(first),
        "--sitemap",
        site.url(second),
        "--max-redirects",
        "1",
        "--max-urls",
        "3",
        "--dry-run",
    )

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    estimate = result["estimate"]
    assert estimate["urls"] == estimate["urls_listed"] == 2
    assert estimate["sitemaps_read"] == 1
    assert estimate["sitemaps_failed"] == 0
    assert estimate["confidence"] == "high"
    assert [w["code"] for w in result["warnings"]] == ["estimate_exceeds_max_urls"]
    assert result["warnings"][0]["details"] == {"urls": 5, "max_urls": 3}
    assert sorted(r.path for r in site.requests) == ["/middle", "/robots.txt", "/set", "/start"]


@pytest.mark.parametrize("siblings", [["/index", "/short"], ["/short", "/index"]])
def test_a_redirect_to_an_index_keeps_the_shallower_path(
    temp_workspace: TempWorkspace, fixture_site: StartSite, siblings: list[str]
) -> None:
    site = fixture_site(
        Site(
            {
                "/root": SitemapIndex(["/first"]),
                "/first": SitemapIndex(siblings),
                "/index": SitemapIndex(["/both"]),
                "/short": Redirect("/hop"),
                "/hop": Redirect("/both"),
                "/both": SitemapIndex(["/last"]),
                "/last": Sitemap(["/one"]),
            }
        )
    )

    reply = run_cli("crawl", "--sitemap", site.url("/root"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    estimate = reply.json()["estimate"]
    assert estimate["urls"] == estimate["urls_listed"] == 1
    assert estimate["sitemaps_read"] == 5
    assert estimate["sitemaps_failed"] == 0
    assert estimate["confidence"] == "high"
    assert sorted(r.path for r in site.requests) == [
        "/both",
        "/first",
        "/hop",
        "/index",
        "/last",
        "/robots.txt",
        "/root",
        "/short",
    ]


def test_a_redirect_loop_across_queued_files_is_one_failure(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Redirect("/hop"),
                "/hop": Redirect("/b"),
                "/b": Redirect("/hop"),
                "/other": Redirect("/a"),
            }
        )
    )
    reply = run_cli(
        "crawl",
        "--sitemap",
        site.url("/a"),
        "--sitemap",
        site.url("/b"),
        "--sitemap",
        site.url("/other"),
        "--dry-run",
    )

    assert reply.exit_code == 0, reply.stderr
    estimate = reply.json()["estimate"]
    assert estimate["sitemaps_failed"] == 1
    assert estimate["confidence"] == "low"
    assert_incomplete(estimate["explanation"])
    assert [r.path for r in site.requests] == ["/robots.txt", "/a", "/hop", "/b", "/other"]


def test_only_started_file_hops_spend_the_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Redirect("/b"),
                "/b": Redirect("/past"),
                "/past": Sitemap(["/never"]),
                "/omit": Sitemap(["/skip"]),
                "/index": SitemapIndex(["/a", "/omit"]),
            }
        )
    )

    reply = run_cli(
        "crawl",
        "--sitemap",
        site.url("/index"),
        "--max-redirects",
        "1",
        "--exclude",
        "/omit$",
        "--max-urls",
        "2",
        "--dry-run",
    )

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert [r.path for r in site.requests] == ["/robots.txt", "/index", "/a", "/b"]
    assert result["estimate"]["urls"] == result["estimate"]["urls_listed"] == 0
    assert result["estimate"]["sitemaps_read"] == 1
    assert result["estimate"]["confidence"] == "low"
    assert [w["code"] for w in result["warnings"]] == ["estimate_exceeds_max_urls"]
    assert result["warnings"][0]["details"] == {"urls": 3, "max_urls": 2}
