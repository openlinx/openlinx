"""Exercise the installed Skill's commands and recipes through the public CLI."""

import re
import shlex
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Site, Status
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.workspace import TempWorkspace


def test_recipe_sql_returns_the_expected_rows(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    large = "<title>Large</title><body>" + "readme " * 800 + "</body>"
    site = fixture_site(
        Site(
            {
                "/": Page(
                    body=(
                        '<title>Home</title><meta name="description" content="Home">'
                        '<a href="/broken">Broken</a><a href="/missing">Missing</a>'
                        '<a href="/noindex-header">Header</a><a href="/large?id=7">Large</a>'
                        '<a href="/old">Old</a>'
                    )
                ),
                "/broken": Status(code=404, body="<title>Broken</title>"),
                "/missing": Page(body="<p>Untitled</p>"),
                "/noindex-header": Page(
                    body="<title>Header</title>", headers=(("X-Robots-Tag", "noindex"),)
                ),
                "/large": Page(body=large),
                "/old": Redirect("/large?id=7"),
            }
        )
    )
    crawl = run_cli("crawl", site.url("/"), "--max-urls", "10")
    assert crawl.exit_code == 0, crawl.stderr
    assert crawl.json()["state"] == "completed"
    crawl_id = crawl.json()["crawl_id"]
    result = run_cli("skill", "install", "--project", "--target", "codex")
    assert result.exit_code == 0, result.stderr
    references = temp_workspace.root / ".agents/skills/openlinx/references"
    recipes = (references / "recipes.md").read_text(encoding="utf-8")
    headings_and_sql = re.findall(
        r"^## ([^\n]+)\n(?:(?!^## ).)*?^```sql\n(.*?)\n```", recipes, re.M | re.S
    )
    expected = {
        "Pages with an exact query parameter": [[site.url("/large?id=7")]],
        "Error Pages and their inlinks": [[site.url("/broken"), 404, site.url("/")]],
        "Indexable Pages missing a title or meta description": [
            [site.url("/large?id=7"), "Large", None],
            [site.url("/missing"), None, None],
        ],
        "Non-Indexable Pages and their reasons": [
            [site.url("/broken"), "client_error"],
            [site.url("/noindex-header"), "noindex"],
        ],
        "Largest Pages": [
            [site.url("/large?id=7"), 5633],
            [site.url("/"), 206],
            [site.url("/broken"), 21],
            [site.url("/noindex-header"), 21],
            [site.url("/missing"), 15],
        ],
        "Internal redirect targets": [[site.url("/old"), site.url("/large?id=7")]],
        "URLs with an X-Robots-Tag response header": [[site.url("/noindex-header"), "noindex"]],
    }
    assert len(headings_and_sql) == len(expected) == len(re.findall(r"^```sql$", recipes, re.M))
    assert {heading for heading, _ in headings_and_sql} == expected.keys()
    for heading, query in headings_and_sql:
        result = run_cli("sql", query, "--crawl", crawl_id)
        assert result.exit_code == 0, (heading, result.stderr)
        assert result.json()["rows"] == expected[heading], heading

    rule_query = re.search(r'linx sql "(SELECT reproduce_sql[^"]+)"', recipes)
    assert rule_query is not None
    recorded = run_cli(
        "sql", rule_query[1].replace("<rule-id>", "title-missing"), "--crawl", crawl_id
    )
    assert recorded.exit_code == 0, recorded.stderr
    ((rule_sql,),) = recorded.json()["rows"]
    affected = run_cli("sql", rule_sql, "--crawl", crawl_id)
    assert affected.exit_code == 0, affected.stderr
    (affected_row,) = affected.json()["rows"]
    assert affected_row[1:] == [None]
    addresses = run_cli("sql", "SELECT id, url FROM urls", "--crawl", crawl_id)
    assert addresses.exit_code == 0, addresses.stderr
    assert dict(addresses.json()["rows"])[affected_row[0]] == site.url("/missing")

    stored = run_cli("sql", "SELECT schema_version FROM crawl", "--crawl", crawl_id)
    assert stored.exit_code == 0, stored.stderr
    ((schema_version,),) = stored.json()["rows"]
    reference = (references / "sql-schema.md").read_text(encoding="utf-8")
    assert f"Schema version: {schema_version}" in reference.splitlines()


def test_installed_guidance_uses_available_commands(temp_workspace: TempWorkspace) -> None:
    install = run_cli("skill", "install", "--target", "codex", "--project")
    assert install.exit_code == 0, install.stderr
    root = temp_workspace.root / ".agents/skills/openlinx"
    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    fields, body = skill.removeprefix("---\n").split("\n---\n", 1)
    assert fields.startswith("name: openlinx\n")
    assert "license: Apache-2.0\n" in fields
    assert "generator: openlinx\n" in fields
    (description,) = re.findall(r'^description: "(.+)"$', fields, re.M)
    assert 1 <= len(description) <= 1024
    for topic in (
        "seo audit",
        "crawl",
        "broken links",
        "redirects",
        "meta descriptions",
        "canonical",
        "indexability",
        "seo report",
    ):
        assert topic in description.lower()
    references = re.findall(r"\]\((references/[^)]+)\)", body)
    assert len(body.splitlines()) <= 500
    assert set(references) == {
        "references/columns.md",
        "references/commands.md",
        "references/recipes.md",
        "references/rules.md",
        "references/sql-schema.md",
    }
    assert all((root / reference).is_file() for reference in references)
    columns = (root / "references/columns.md").read_text(encoding="utf-8")
    link_score = columns.split("## `link_score`\n", 1)[1].split("\n## ", 1)[0]
    assert "v0.2" in link_score

    metadata = {entry["name"]: entry for entry in run_cli("commands").json()["commands"]}

    examples = []
    for path in root.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        examples.extend(re.findall(r"^`{3}[^\n]*\n(.*?)^`{3}", text, re.S | re.M))
        if path.name in ("SKILL.md", "recipes.md"):
            examples.extend(re.findall(r"`(linx [^`\n]+)`", text))
    checked = set()
    for example in examples:
        for line in example.splitlines():
            if line == "linx --version" or not line.startswith("linx "):
                continue
            args = shlex.split(re.sub(r"<[^>]+>", "sample", line))
            name = next(
                (
                    candidate
                    for candidate in sorted(metadata, key=len, reverse=True)
                    if args[1 : 1 + len(candidate.split())] == candidate.split()
                ),
                None,
            )
            assert name is not None, line
            checked.add(name)
            accepted = {
                flag
                for option in metadata[name]["options"]
                for flag in (option["name"], option["short"])
                if flag
            }
            flags = [part.split("=", 1)[0] for part in args[1:] if part.startswith("-")]
            assert set(flags) <= accepted, line
    assert {"crawl", "issues", "status", "sql", "skill install"} <= checked


def test_flags_of_skill_install(temp_workspace: TempWorkspace) -> None:
    help_result = run_cli("skill", "install", "--help")
    assert help_result.exit_code == 0, help_result.stderr
    assert b"--require-missing" in help_result.stdout

    result = run_cli("commands", "--format", "json")
    assert result.exit_code == 0, result.stderr
    (command,) = [item for item in result.json()["commands"] if item["name"] == "skill install"]
    options = {option["name"]: option for option in command["options"]}
    assert options["--target"]["choices"] == ["claude", "codex", "all"]
    assert options["--target"]["default"] == "all"
    option = options["--require-missing"]
    assert option["required"] is False
    assert option["global"] is False
    assert option["setting"] is None
    assert "--force" in option["description"]
    assert not list(temp_workspace.root.iterdir())

    install = run_cli("skill", "install", "--target", "codex", "--project")
    assert install.exit_code == 0, install.stderr
    reference = temp_workspace.root / ".agents/skills/openlinx/references/commands.md"
    commands = reference.read_text(encoding="utf-8")
    section = commands.split("## linx skill install\n", 1)[1].split("\n## ", 1)[0]
    target = '`--target` (choice). Default `"all"`. Accepted values `claude`, `codex`, `all`.'
    assert target in section
    for flag in ("--project", "--force", "--require-missing"):
        assert options[flag]["type"] == "boolean"
        assert options[flag]["default"] is False
        assert f"`{flag}` (boolean). Default `false`." in section


def test_quick_check_reads_the_crawl_it_started(
    tmp_path: Path, isolated_home: Path, monkeypatch: pytest.MonkeyPatch, fixture_site: StartSite
) -> None:
    workspace = tmp_path / "selected Workspace"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    initialized = run_cli_process("init")
    assert initialized.exit_code == 0, initialized.stderr
    installed = run_cli_process("skill", "install", "--project", "--target", "codex")
    assert installed.exit_code == 0, installed.stderr
    skill = (workspace / ".agents/skills/openlinx/SKILL.md").read_text(encoding="utf-8")
    quick = skill.split("## Quick check\n", 1)[1].split("\n## ", 1)[0]
    launch, summarize, issues = (
        shlex.split(example) for example in re.findall(r"`linx ([^`\n]+)`", quick)
    )
    assert [launch[0], summarize[0], issues[0]] == ["crawl", "summary", "issues"]

    site = fixture_site(
        Site(
            {
                "/first": Page(body="<h1>First</h1>"),
                "/second": Page(body='<title>Second</title><a href="/leaf">Leaf</a>'),
                "/leaf": Page(body="<title>Leaf</title>"),
            }
        )
    )
    values = {"<url>": site.url("/first"), "<requests>": "10", "<workspace>": str(workspace)}
    first = run_cli_process(
        *(values.get(arg, arg) for arg in launch), timeout=CRAWL_PROCESS_TIMEOUT
    )
    assert first.exit_code == 0, first.stderr
    assert (first.json()["state"], first.json()["pages"]) == ("completed", 1)
    values["<id>"] = first.json()["crawl_id"]

    second = run_cli_process(
        "crawl", site.url("/second"), "--max-urls", "10", timeout=CRAWL_PROCESS_TIMEOUT
    )
    assert second.exit_code == 0, second.stderr
    assert (second.json()["state"], second.json()["pages"]) == ("completed", 2)
    assert second.json()["crawl_id"] != values["<id>"]
    latest = run_cli_process("summary")
    assert latest.exit_code == 0, latest.stderr
    assert latest.json()["crawl"]["seeds"] == [site.url("/second")]

    # First prove what the examples select where latest exists. Then run the same
    # examples from its parent to exercise their explicit Workspace option.
    for folder in (workspace, tmp_path):
        monkeypatch.chdir(folder)
        summary = run_cli_process(*(values.get(arg, arg) for arg in summarize))
        assert summary.exit_code == 0, summary.stderr
        assert (summary.json()["crawl"]["seeds"], summary.json()["totals"]["pages"]) == (
            [site.url("/first")],
            1,
        )
        listed = run_cli_process(*(values.get(arg, arg) for arg in issues))
        assert listed.exit_code == 0, listed.stderr
        counts = {item["rule_id"]: item["affected_count"] for item in listed.json()["items"]}
        assert counts.get("title-missing") == 1, counts
        assert "h1-missing" not in counts

    assert "`crawl_id`" in quick
    assert not list(isolated_home.iterdir())


def test_large_crawl_followups_use_the_selected_workspace_and_resume_budget(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    workspace = temp_workspace.root / "selected Workspace"
    selected = ("--workspace", str(workspace))
    assert run_cli("init", *selected).exit_code == 0
    site = fixture_site(
        Site(
            {"/": Page(body='<a href="/next">Next</a>'), "/next": Page(body="<title>Next</title>")}
        )
    )
    first = run_cli("crawl", site.url("/"), *selected, "--max-urls", "1")
    assert first.exit_code == 0, first.stderr
    assert (first.json()["state"], first.json()["stop_reason"]) == ("stopped", "max_urls")
    crawl = ("--crawl", first.json()["crawl_id"])

    installed = run_cli("skill", "install", "--project", "--target", "codex")
    assert installed.exit_code == 0, installed.stderr
    skill = (temp_workspace.root / ".agents/skills/openlinx/SKILL.md").read_text(encoding="utf-8")
    large = skill.split("## Large Crawl\n", 1)[1].split("\n## ", 1)[0]
    assert "Keep the same Workspace for every follow-up Command." in large
    assert "pass the same `--workspace`" in large.lower()
    resume = re.search(r"`linx (resume --crawl <id> --max-urls <higher>)`", large)
    assert resume is not None
    assert re.search(r"`max_urls`.*?agree (?:on )?a higher URL request budget", large, re.S)

    wrong = run_cli("status", *crawl)
    assert wrong.exit_code == 4
    assert [error["code"] for error in wrong.errors()] == ["crawl_not_found"]
    status = run_cli("status", *crawl, *selected)
    assert status.exit_code == 0, status.stderr
    assert (status.json()["state"], status.json()["stop_reason"]) == ("stopped", "max_urls")
    assert run_cli("issues", *crawl, *selected).exit_code == 0
    exhausted = run_cli("resume", *crawl, *selected)
    assert exhausted.exit_code == 2
    assert [error["code"] for error in exhausted.errors()] == ["limit_reached"]

    args = shlex.split(resume[1].replace("<id>", crawl[1]).replace("<higher>", "10"))
    resumed = run_cli(*args, *selected)
    assert resumed.exit_code == 0, resumed.stderr
    assert (resumed.json()["state"], resumed.json()["stop_reason"]) == ("completed", None)
    pages = run_cli("sql", "SELECT COUNT(*) FROM pages", *crawl, *selected)
    assert pages.exit_code == 0, pages.stderr
    assert pages.json()["rows"] == [[2]]
