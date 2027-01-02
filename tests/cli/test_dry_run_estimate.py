"""Measure the inventory and the HTTP requests of a Crawl preview together."""

import re

import pytest

from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Robots, Site, Sitemap, SitemapIndex, Status
from tests.support.cli import run_cli
from tests.support.network import closed_port
from tests.support.preview_diagnostics import (
    assert_above_limit,
    assert_incomplete,
    assert_network_hint,
)
from tests.support.proxy import StartProxy
from tests.support.workspace import TempWorkspace


def test_sitemaps_named_in_robots_txt_are_counted(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Page(body="Sitemap: {{base_url}}/catalog.xml", template=True),
                "/catalog.xml": Page(
                    body=(
                        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                        "<url><loc>{{base_url}}/a</loc></url>"
                        "<url><loc>{{base_url}}/b</loc></url>"
                        "<url><loc>{{base_url}}/c</loc></url>"
                        "<url><loc>http://other.test/x</loc></url></urlset>"
                    ),
                    template=True,
                ),
            }
        )
    )

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    estimate = reply.json()["estimate"]
    explanation = estimate.pop("explanation")
    assert estimate == {
        "urls": 3,
        "basis": "sitemaps",
        "confidence": "medium",
        "urls_listed": 4,
        "sitemaps_read": 1,
        "sitemaps_failed": 0,
    }
    assert re.search(
        r"Follow links (?:Crawl )?(?:usually|typically) (?:finds|discovers) more Pages "
        r"than (?:its |the )?sitemaps",
        explanation,
    ), explanation
    assert re.search(r"also (?:requests|fetches) Resources and External URLs", explanation)


def test_only_robots_txt_and_sitemaps_are_requested(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Page(body="Sitemap: {{base_url}}/sitemap.xml", template=True),
                "/sitemap.xml": Sitemap(["/a"]),
                "/": Page(body="Seed"),
                "/a": Page(body="Listed"),
            }
        )
    )

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    assert reply.json()["estimate"]["urls"] == 1
    assert [r.path for r in site.requests] == ["/robots.txt", "/sitemap.xml"]


def test_the_scope_filters_the_count(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Page(body="Sitemap: {{base_url}}/sitemap.xml", template=True),
                "/sitemap.xml": Sitemap(["/blog/a", "/blog/b", "/shop/c"]),
            }
        )
    )

    reply = run_cli("crawl", site.url("/blog/"), "--scope", "subfolder", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    estimate = reply.json()["estimate"]
    assert estimate["urls"] == 2
    assert estimate["urls_listed"] == 3


def test_no_sitemap_means_no_estimate(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site({"/robots.txt": Robots("User-agent: *\nAllow: /"), "/sitemap.xml": Status(404)})
    )

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert [r.path for r in site.requests] == ["/robots.txt", "/sitemap.xml"]
    assert result["warnings"] == []
    estimate = result["estimate"]
    assert estimate["urls"] is None
    assert estimate["basis"] == estimate["confidence"] == "none"
    assert estimate["sitemaps_read"] == 0
    assert estimate["sitemaps_failed"] == 1
    assert_incomplete(estimate["explanation"])


def test_a_list_is_counted_exactly(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/a": Page(body="A"), "/b": Page(body="B")}))
    path = temp_workspace.root / "urls.txt"
    path.write_text("\n".join(site.url(p) for p in ("/a", "/a#x", "/b")), encoding="utf-8")

    reply = run_cli("crawl", "--list", "urls.txt", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    estimate = reply.json()["estimate"]
    assert estimate["urls"] == 2
    assert estimate["urls_listed"] == 3
    assert estimate["basis"] == "list"
    assert estimate["confidence"] == "high"
    assert estimate["sitemaps_read"] == estimate["sitemaps_failed"] == 0
    assert not site.requests


def test_too_many_sitemaps_lower_the_confidence(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    paths = [f"/file{i}.xml" for i in range(60)]
    site = fixture_site(
        Site(
            {
                "/robots.txt": Page(body="Sitemap: {{base_url}}/index.xml", template=True),
                "/index.xml": SitemapIndex(paths),
                **{path: Sitemap([f"/p{i}"]) for i, path in enumerate(paths)},
            }
        )
    )

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    estimate = reply.json()["estimate"]
    assert estimate["sitemaps_read"] == 50
    assert estimate["sitemaps_failed"] == 0
    assert estimate["urls"] == estimate["urls_listed"] == 49
    assert estimate["confidence"] == "low"
    assert_incomplete(estimate["explanation"])
    assert [r.path for r in site.requests] == ["/robots.txt", "/index.xml", *paths[:49]]


@pytest.mark.parametrize("override", [(), ("--ignore-robots",)])
def test_external_maps_keep_their_own_policy_and_receive_no_credentials(
    temp_workspace: TempWorkspace,
    fixture_hosts: StartHosts,
    fixture_proxy: StartProxy,
    override: tuple[str, ...],
) -> None:
    hosts = fixture_hosts(
        Site(
            {
                "/robots.txt": Robots(
                    "Sitemap: http://other.test/blocked\nSitemap: http://other.test/public"
                ),
            }
        ),
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /blocked"),
                "/blocked": Page(body="http://site.test/a"),
                "/public": Page(body="http://site.test/b"),
            }
        ),
    )
    proxy = fixture_proxy(hosts.resolver)

    reply = run_cli(
        "crawl",
        "http://site.test/",
        "--dry-run",
        *override,
        "--auth",
        "alice:example-value",
        "--header",
        "X-Env: staging",
        "--proxy",
        proxy.url,
    )

    assert reply.exit_code == 0, reply.stderr
    assert [r.path for r in hosts.site.requests] == ["/robots.txt"]
    assert hosts.site.requests[0].headers["X-Env"] == "staging"
    assert hosts.site.requests[0].headers["Authorization"].startswith("Basic ")
    assert [r.path for r in hosts.other.requests] == ["/robots.txt", "/public"]
    for request in hosts.other.requests:
        assert "Authorization" not in request.headers
        assert "X-Env" not in request.headers
    estimate = reply.json()["estimate"]
    assert estimate["confidence"] == "low"
    assert estimate["urls"] == estimate["sitemaps_read"] == estimate["sitemaps_failed"] == 1


def test_an_estimate_above_the_url_limit_is_flagged(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/sitemap.xml": Sitemap([f"/item/{i}" for i in range(12)])}))

    reply = run_cli("crawl", site.url("/"), "--max-urls", "10", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["estimate"]["urls"] == 12
    assert [w["code"] for w in result["warnings"]] == ["estimate_exceeds_max_urls"]
    warning = result["warnings"][0]
    assert warning["details"] == {"urls": 12, "max_urls": 10}
    assert_above_limit(warning["message"], 12, 10)

    equal = run_cli("crawl", site.url("/"), "--max-urls", "12", "--dry-run")

    assert equal.exit_code == 0, equal.stderr
    assert equal.json()["warnings"] == []


def test_a_list_limit_counts_distinct_valid_seeds(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({}))
    lines = f"# input\n/invalid\n{site.url('/a')}\n{site.url('/a#x')}\n{site.url('/b')}\n"

    reply = run_cli("crawl", "--list", "-", "--max-urls", "1", "--dry-run", input=lines)

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["estimate"]["urls_listed"] == 3
    assert result["estimate"]["urls"] == 2
    assert [w["code"] for w in result["warnings"]] == [
        "list_invalid_lines",
        "list_from_stdin",
        "estimate_exceeds_max_urls",
    ]
    assert result["warnings"][-1]["details"] == {"urls": 2, "max_urls": 1}
    assert not site.requests


def test_an_unreachable_sitemap_still_returns_the_plan(temp_workspace: TempWorkspace) -> None:
    url = f"http://127.0.0.1:{closed_port()}/sitemap.xml"

    reply = run_cli("crawl", "--sitemap", url, "--dry-run", "--retries", "0")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["command"]["argv"] == ["linx", "crawl", "--sitemap", url, "--retries", "0"]
    assert result["estimate"]["urls"] is None
    assert result["estimate"]["confidence"] == "none"
    explanation = result["estimate"]["explanation"]
    assert re.search(r"\b(?:size|count) (?:is|remains) unknown\b", explanation, re.I), explanation
    assert [w["code"] for w in result["warnings"]] == ["estimate_unavailable"]
    assert_network_hint(result["warnings"][0]["hint"])
    assert not list(temp_workspace.home.rglob("*.sqlite"))
