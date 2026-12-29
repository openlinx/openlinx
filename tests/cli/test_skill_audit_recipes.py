"""Check what the installed audit recipes establish about one selected Crawl."""

import re
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Robots, Site
from tests.fixture_site.server import ServerHandle
from tests.support.cli import CliResult, run_cli
from tests.support.skill import install_project_skill, skill_section
from tests.support.workspace import TempWorkspace


@pytest.fixture
def installed_recipes(temp_workspace: TempWorkspace) -> str:
    folder = install_project_skill(temp_workspace.root)
    return (folder / "references/recipes.md").read_text(encoding="utf-8")


def test_incomplete_results(installed_recipes: str) -> None:
    preamble = installed_recipes.partition("\n## ")[0]
    for term in ("Workspace", "Seed", "Scope", "crawl.state", "truncated"):
        assert term in preamble
    assert "linx sql --crawl <id> --file <file> --limit 100" in preamble
    assert "If results are truncated, leave absence unconfirmed." in " ".join(preamble.split())


@pytest.fixture
def audit_site(fixture_site: StartSite) -> ServerHandle:
    return fixture_site(
        Site(
            {
                "/": Page(
                    body=(
                        '<a href="/old">Old</a><a href="/old">Also old</a>'
                        '<a href="/closed">Closed</a>'
                    )
                ),
                "/old": Redirect("/boots"),
                "/boots": Page(body="<title>Boots</title>"),
                "/closed": Page(body="<title>Closed</title>"),
                "/robots.txt": Robots("User-agent: *\nDisallow: /closed\n"),
            }
        )
    )


def _crawl(site: ServerHandle, *options: str) -> str:
    crawl = run_cli("crawl", site.url("/"), *options)
    assert crawl.exit_code == 0, crawl.stderr
    assert crawl.json()["state"] == "completed"
    crawl_id: str = crawl.json()["crawl_id"]
    return crawl_id


def _run_recipe(recipes: str, heading: str, crawl_id: str) -> CliResult:
    section = skill_section(recipes, heading)
    (query,) = re.findall(r"^```sql\n(.*?)\n```$", section, re.M | re.S)
    path = Path("recipe.sql")
    path.write_text(query, encoding="utf-8")
    result = run_cli("sql", "--crawl", crawl_id, "--file", str(path), "--limit", "100")
    assert result.exit_code == 0, (heading, result.stderr)
    return result


def test_repeated_link_and_redirect(installed_recipes: str, audit_site: ServerHandle) -> None:
    result = _run_recipe(installed_recipes, "Internal Links from an entrance", _crawl(audit_site))
    assert result.json()["rows"] == [
        [audit_site.url("/"), audit_site.url("/closed"), 1, None],
        [audit_site.url("/"), audit_site.url("/old"), 2, audit_site.url("/boots")],
    ]


def test_disconnected_pair(installed_recipes: str) -> None:
    section = skill_section(installed_recipes, "Internal Links from an entrance")
    example, retest, check = " ".join(section.replace("`", "").split()).partition("Retest")
    assert "/a → /b → /a is unreachable from /" in example
    assert "1 click per hyperlink" in example
    assert "0 clicks per HTTP redirect" in example
    assert re.search(r"Crawl Depth\b[^.]*\bLinks\b[^.]*\bfrom the Seed\b", example)
    assert retest
    assert {"/a", "/b", "/boots"} <= set(re.findall(r"/[a-z]+", check.partition("Source")[0]))


def test_skipped_url(installed_recipes: str, audit_site: ServerHandle) -> None:
    result = _run_recipe(installed_recipes, "Access under robots.txt", _crawl(audit_site))
    assert result.json()["rows"] == [
        [audit_site.url("/closed"), "ok", 1, "blocked_by_robots_txt", None]
    ]
    assert all(request.path != "/closed" for request in audit_site.requests)


def test_recorded_override(installed_recipes: str, audit_site: ServerHandle) -> None:
    crawl_id = _crawl(audit_site, "--ignore-robots")
    result = _run_recipe(installed_recipes, "Access under robots.txt", crawl_id)
    assert result.json()["rows"] == [[audit_site.url("/closed"), "ok", 1, None, 200]]
    assert any(request.path == "/closed" for request in audit_site.requests)


def test_crawler_and_search_engine_evidence(installed_recipes: str) -> None:
    section = skill_section(installed_recipes, "Access under robots.txt")
    for term in ("origin", "robots_user_agent", "ignore_robots", "noindex"):
        assert re.search(rf"\b{term}\b", section)
    assert "A skipped URL gives no evidence of search engine indexing." in " ".join(section.split())
