"""Check what the installed audit recipes establish about one selected Crawl."""

import re
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Robots, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.support.cli import CliResult, run_cli
from tests.support.skill import AUDIT_RECIPE_HEADINGS, install_project_skill, skill_section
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


def _site_with_redirect(old: Redirect | Status) -> Site:
    return Site(
        {
            "/": Page(
                body=(
                    '<a href="/old">Old</a><a href="/old">Also old</a><a href="/closed">Closed</a>'
                )
            ),
            "/old": old,
            "/boots": Page(body="<title>Boots</title>"),
            "/closed": Page(body="<title>Closed</title>"),
            "/robots.txt": Robots("User-agent: *\nDisallow: /closed\n"),
        }
    )


@pytest.fixture
def audit_site(fixture_site: StartSite) -> ServerHandle:
    return fixture_site(_site_with_redirect(Redirect("/boots")))


def _crawl(site: ServerHandle, *options: str) -> str:
    crawl = run_cli("crawl", site.url("/"), *options)
    assert crawl.exit_code == 0, crawl.stderr
    assert crawl.json()["state"] == "completed"
    crawl_id: str = crawl.json()["crawl_id"]
    return crawl_id


def _run_recipe(recipes: str, heading: str, crawl_id: str, suffix: str = "") -> CliResult:
    section = skill_section(recipes, heading)
    (query,) = re.findall(r"^```sql\n(.*?)\n```$", section, re.M | re.S)
    path = Path("recipe.sql")
    path.write_text(query + suffix, encoding="utf-8")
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


def test_url_without_a_page(installed_recipes: str, audit_site: ServerHandle) -> None:
    result = _run_recipe(installed_recipes, "XML sitemap coverage", _crawl(audit_site))
    assert result.json()["columns"][2] == "has_page"
    assert result.json()["rows"] == [
        [audit_site.url("/"), 200, 1, None],
        [audit_site.url("/boots"), 200, 1, None],
        [audit_site.url("/closed"), None, 0, None],
        [audit_site.url("/old"), 301, 0, None],
    ]


def test_redirect_with_html(installed_recipes: str, fixture_site: StartSite) -> None:
    old = Status(301, body="<title>Moved</title>", headers=(("Location", "/boots"),))
    site = fixture_site(_site_with_redirect(old))
    result = _run_recipe(installed_recipes, "XML sitemap coverage", _crawl(site))
    assert [row for row in result.json()["rows"] if row[0] == site.url("/old")] == [
        [site.url("/old"), 301, 1, "redirected"]
    ]


def test_cli_limit_exposes_incomplete_results(
    installed_recipes: str, fixture_site: StartSite
) -> None:
    paths = [f"/closed/{i:03d}" for i in range(101)] + ["/a%2fb", "/a/b"]
    site = fixture_site(
        Site(
            {
                "/": Page(body="".join(f'<a href="{path}">Item</a>' for path in paths)),
                # The fixture routes on the decoded path but logs both request targets.
                "/a/b": Page(body="<title>Open</title>"),
                "/robots.txt": Robots("User-agent: *\nDisallow: /closed/\n"),
            }
        )
    )
    crawl_id = _crawl(site, "--max-urls", "120")
    assert {"/a%2Fb", "/a/b"} <= {request.path for request in site.requests}
    assert "`LIMIT -1 OFFSET 100`" in installed_recipes.partition("\n## ")[0]
    for heading, remaining in zip(AUDIT_RECIPE_HEADINGS, (3, 1, 4), strict=True):
        result = _run_recipe(installed_recipes, heading, crawl_id).json()
        assert result["row_count"] == 100, heading
        assert result["truncated"] is True, heading
        if heading == "XML sitemap coverage":
            assert result["rows"][:3] == [
                [site.url("/"), 200, 1, None],
                [site.url("/a%2Fb"), 200, 1, None],
                [site.url("/a/b"), 200, 1, None],
            ]
        tail = _run_recipe(installed_recipes, heading, crawl_id, "\nLIMIT -1 OFFSET 100").json()
        assert tail["row_count"] == remaining, heading
        assert tail["truncated"] is False, heading


def test_missing_child_and_complete_comparison(installed_recipes: str) -> None:
    section = skill_section(installed_recipes, "XML sitemap coverage")
    for step in (
        "wanted = /boots, /new",
        "child 1 = /boots, /old",
        "child 2 unavailable → missing unknown",
        "child 2 = /boots → missing /new, extra /old",
        "/new absent from Crawl → response unknown",
    ):
        assert step in section


def test_distinct_escaped_paths(installed_recipes: str) -> None:
    section = skill_section(installed_recipes, "XML sitemap coverage")
    xml = "<loc>https://site.test/a%2Fb?x=1&amp;y=2</loc>"
    url = "https://site.test/a%2Fb?x=1&y=2"
    assert xml in section
    assert url in section.partition(xml)[2]
    assert "Keep /a%2Fb and /a/b distinct." in " ".join(section.split())


def test_source_and_retest(installed_recipes: str) -> None:
    sources = (
        ("seo-internal-links", "references/reachability.md"),
        ("seo-indexability", "references/robots.md"),
        ("seo-indexability", "references/sitemap.md"),
    )
    for heading, (guide, path) in zip(AUDIT_RECIPE_HEADINGS, sources, strict=True):
        section = skill_section(installed_recipes, heading).partition("<!--")[0]
        assert len(re.findall(r"^```sql$", section, re.M)) == 1, heading
        instructions, _, source = section.partition("**Source**")
        retest = instructions.partition("**Retest**")[2]
        assert retest.strip(" —\n"), heading
        for term in (guide, "v1.0.0-rc.5", path, "MIT"):
            assert term in source, heading


def test_project_navigation(temp_workspace: TempWorkspace) -> None:
    folder = install_project_skill(temp_workspace.root)
    skill = (folder / "SKILL.md").read_text(encoding="utf-8")
    before_quick_check = " ".join(skill.partition("\n## Quick check\n")[0].split())
    assert "continue to Quick check" not in before_quick_check
    for term in ("saved Crawl", "skip Quick check", "Workspace", "--crawl <id>", "Recipes"):
        assert term in before_quick_check, term
    recipes = (folder / "references/recipes.md").read_text(encoding="utf-8")
    for heading in AUDIT_RECIPE_HEADINGS:
        assert f"[{heading}](references/recipes.md)" in skill, heading
        assert recipes.splitlines().count(f"## {heading}") == 1, heading


def test_windows_project_installation(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = temp_workspace.root / "Site проверка"
    project.mkdir()
    monkeypatch.chdir(project)
    result = run_cli("skill", "install", "--target", "claude", "--project")
    assert result.exit_code == 0, result.stderr
    recipes = project / ".claude/skills/openlinx/references/recipes.md"
    assert "## XML sitemap coverage" in recipes.read_text(encoding="utf-8").splitlines()
