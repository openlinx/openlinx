"""Exercise the installed Skill's commands and recipes through the public CLI."""

import re
import shlex
from pathlib import Path

import pytest
import yaml

from openlinx.services.schema_doc import parse_tables
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.skill import (
    AUDIT_RECIPE_HEADINGS,
    check_upgrade_advice,
    install_project_skill,
    installed_instructions,
    skill_section,
)
from tests.support.workspace import TempWorkspace


@pytest.fixture
def recipe_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> tuple[ServerHandle, str, Path]:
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
    (temp_workspace.root / "openlinx.toml").write_text(
        "[rules.h1-missing]\nenabled = false\n", encoding="utf-8"
    )
    crawl = run_cli("crawl", site.url("/"), "--max-urls", "10")
    assert crawl.exit_code == 0, crawl.stderr
    assert crawl.json()["state"] == "completed"
    crawl_id = crawl.json()["crawl_id"]
    folder = install_project_skill(temp_workspace.root)
    references = folder / "references"
    return site, crawl_id, references


def test_recipe_sql_returns_the_expected_rows(recipe_crawl: tuple[ServerHandle, str, Path]) -> None:
    site, crawl_id, references = recipe_crawl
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
    assert expected
    # The audit recipes need a different site with repeated Links and a robots.txt skip.
    queries = dict(headings_and_sql)
    assert len(queries) == len(re.findall(r"^```sql$", recipes, re.M))
    assert queries.keys() == expected.keys() | set(AUDIT_RECIPE_HEADINGS)
    for heading in expected:
        assert expected[heading], heading
        result = run_cli("sql", queries[heading], "--crawl", crawl_id)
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


def test_the_recipe_skips_a_disabled_rule(recipe_crawl: tuple[ServerHandle, str, Path]) -> None:
    _, crawl_id, references = recipe_crawl
    recipes = (references / "recipes.md").read_text(encoding="utf-8")
    rule_query = re.search(r'linx sql "(SELECT reproduce_sql[^"]+)"', recipes)
    assert rule_query is not None
    issues = run_cli("issues", "h1-missing", "--crawl", crawl_id)
    assert issues.exit_code == 0, issues.stderr
    assert issues.json()["total"] == 0
    statement = issues.json()["rule"]["reproduce_sql"]
    unfiltered = run_cli("sql", statement, "--crawl", crawl_id)
    assert unfiltered.exit_code == 0, unfiltered.stderr
    assert unfiltered.json()["rows"]

    lookup = run_cli("sql", rule_query[1].replace("<rule-id>", "h1-missing"), "--crawl", crawl_id)
    assert lookup.exit_code == 0, lookup.stderr
    assert lookup.json()["rows"] == []


def test_header_recipe_reads_response_headers(recipe_crawl: tuple[ServerHandle, str, Path]) -> None:
    site, crawl_id, references = recipe_crawl
    recipes = (references / "recipes.md").read_text(encoding="utf-8")
    section = _section(recipes, "URLs with an X-Robots-Tag response header")
    query = section.split("```sql ", 1)[1].split("```", 1)[0]
    assert re.search(r"\bresponse_headers\b", query, re.I)
    assert re.search(r"\bjson_each\s*\(", query, re.I)
    result = run_cli("sql", query, "--crawl", crawl_id)
    assert result.exit_code == 0, result.stderr
    assert result.json()["rows"] == [[site.url("/noindex-header"), "noindex"]]


def test_schema_version_is_stated(recipe_crawl: tuple[ServerHandle, str, Path]) -> None:
    _, crawl_id, references = recipe_crawl
    stored = run_cli("sql", "SELECT schema_version FROM crawl", "--crawl", crawl_id)
    assert stored.exit_code == 0, stored.stderr
    ((schema_version,),) = stored.json()["rows"]
    reference = (references / "sql-schema.md").read_text(encoding="utf-8")
    assert f"Schema version: {schema_version}" in reference.splitlines()


@pytest.fixture
def install_section(temp_workspace: TempWorkspace) -> str:
    install_project_skill(temp_workspace.root)
    return " ".join(installed_instructions(temp_workspace.root, "0.1.0rc1").split())


def test_ask_before_installing(install_section: str) -> None:
    version = install_section.index("linx --version")
    notice = re.search(r"scripts (?:can|may) (?:change|modify) the user PATH", install_section)
    consent = re.search(
        r"(?:Wait for|Obtain) (?:consent|approval) before downloading or installing",
        install_section,
    )
    assert notice
    assert consent
    assert version < notice.start() < consent.start()
    for command in (
        'uv tool install --python 3.14 "openlinx==0.1.0rc1"',
        "curl -fsSL",
        "Invoke-RestMethod",
    ):
        assert consent.end() < install_section.index(command)


def test_newer_uv_tool_outside_path(install_section: str) -> None:
    check, update = install_section.split("linx skill install", 1)
    inventory = check.index("uv tool list --no-cache")
    assert check.index("linx --version") < inventory < check.index("uv tool dir --bin")
    assert re.search(r"even (?:if|when) `linx` is (?:missing from|absent from) PATH", check)
    assert re.search(r"cannot read the inventory, (?:stop|halt)", check)
    assert re.search(r"versions match, (?:skip|omit) installation", check)
    assert re.search(r"Use the (?:newest|latest) installed CLI", check)
    assert re.search(
        r"(?:Use|Run) (?:its|the selected CLI's) absolute path for (?:every|each) command", check
    )
    skip = re.search(r"(?:Skip|Omit) the CLI installation commands", update)
    assert skip
    assert skip.end() < update.index("uv tool install")


def test_agent_verifies_the_installed_tool_outside_path(install_section: str) -> None:
    after_install = install_section.split("-Yes -NoSkill }", 1)[1]
    assert after_install.index("uv tool dir --bin") < after_install.index("linx --version")
    assert re.search(r"(?:by|using) (?:its|the) absolute path", after_install)


def test_newer_cli_leaves_the_skill_in_place(install_section: str) -> None:
    check_upgrade_advice(install_section)
    update, _, _ = install_section.partition("linx skill install")
    assert re.search(r"(?:same|existing) target and scope", update)
    assert re.search(r"(?:discards|removes) local edits", update)
    assert "linx skill install --target codex --project" in install_section


@pytest.fixture
def installed_skill(temp_workspace: TempWorkspace) -> str:
    folder = install_project_skill(temp_workspace.root)
    return (folder / "SKILL.md").read_text(encoding="utf-8")


def _section(skill: str, heading: str) -> str:
    return " ".join(skill_section(skill, heading).split())


def test_quick_check_order(installed_skill: str) -> None:
    quick = _section(installed_skill, "Quick check")
    crawl = quick.index("linx crawl")
    assert "--max-urls <requests>" in quick[crawl:].split("`", 1)[0]
    answer = re.search(r"(?:Answer|Reply) in chat without building a Report", quick)
    assert answer
    assert crawl < quick.index("linx summary") < quick.index("linx issues") < answer.start()


def test_section_crawl_flags(installed_skill: str) -> None:
    section = _section(installed_skill, "Section Crawl check")
    assert "--scope subfolder" in section
    assert "--include" in section
    assert "link metrics are partial" in section


def test_operator_gives_a_url_request_budget(installed_skill: str) -> None:
    large = _section(installed_skill, "Large Crawl")
    assert "`linx crawl <url> --detach --max-urls N`" in large
    assert re.search(
        r"Workspace sets `max_urls = 100` and the user asks for 500 URL requests, "
        r"(?:pass|use) `--max-urls 500`",
        large,
    )


def _check_whole_scope(large: str) -> None:
    assert re.search(
        r"whole Scope without (?:an explicit|a numeric) budget, (?:check|read) "
        r"`\[crawl\]\.max_urls` in the selected Workspace "
        r"before running `linx crawl <url> --detach`",
        large,
    )
    assert re.search(
        r"(?:Check|Verify) the final `state` and `stop_reason` before reporting", large
    )


def test_whole_scope_with_a_workspace_budget(installed_skill: str) -> None:
    large = _section(installed_skill, "Large Crawl")
    _check_whole_scope(large)
    assert re.search(
        r"Before launch, (?:tell|warn) the user about (?:any|the) configured limit", large
    )
    assert re.search(
        r"with `max_urls = 100`, the Crawl (?:may|can) stop after 100 URL requests", large
    )
    assert re.search(r"(?:Omit|Leave out) `--max-urls` to use (?:that|the) Workspace budget", large)
    assert re.search(
        r"`stopped` with `max_urls` (?:means|indicates) the Crawl "
        r"(?:stopped at the|reached its) budget",
        large,
    )


def test_whole_scope_with_no_configured_budget(installed_skill: str) -> None:
    large = _section(installed_skill, "Large Crawl")
    _check_whole_scope(large)
    assert re.search(
        r"(?:With no|Without a) configured limit, (?:omit|leave out) `--max-urls`", large
    )
    assert re.search(
        r"`completed` with a null stop reason (?:means|indicates) the Crawl exhausted its frontier",
        large,
    )


def test_continue_at_a_higher_budget_in_the_selected_workspace(installed_skill: str) -> None:
    large = _section(installed_skill, "Large Crawl")
    assert re.search(
        r"(?:Keep the same|Reuse this) Workspace for "
        r"(?:every follow-up Command|subsequent Commands)",
        large,
    )
    assert re.search(r"(?:Pass|Use) the same `--workspace` value", large)
    assert re.search(
        r"`max_urls` as the stop reason, agree (?:on )?a higher URL request budget "
        r"with the user before running `linx resume --crawl <id> --max-urls <higher>`",
        large,
    )


def test_large_crawl_finds_a_named_workspace_without_local_markers(installed_skill: str) -> None:
    large = _section(installed_skill, "Large Crawl")
    assert "`--workspace-name`" in large
    assert re.search(r"current (?:directory|folder).*?parents", large)
    assert re.search(r"nearest (?:named Workspace|named root) or", large)
    assert "`openlinx.toml`" in large
    assert "`.openlinx/`" in large
    assert re.search(
        r"`~/\.openlinx/workspaces/shop/crawls/` (?:selects|uses) `shop` even without", large
    )
    assert "`~/.openlinx/workspaces/<name>/openlinx.toml`" in large
    assert "`~/.openlinx/openlinx.toml`" in large


def test_large_crawl_uses_the_generated_host_label_for_site_budgets(installed_skill: str) -> None:
    large = _section(installed_skill, "Large Crawl")
    for example in (
        "xn--bcher-kva.example",
        "ipv6~2001-db8--1",
        "host~con.example-f184a16e54af9f9f",
    ):
        assert f"`{example}`" in large
    assert "SHA-256" in large


def test_codex_network_and_workspace(installed_skill: str) -> None:
    guardrails = _section(installed_skill, "Guardrails")
    assert "Codex" in guardrails
    assert re.search(
        r"(?:^| )- (?:In Codex, )?(?:ask|prompt) the user to (?:approve|allow) network access",
        guardrails,
        re.I,
    )
    assert "network_access = true" in guardrails
    assert "[sandbox_workspace_write]" in guardrails
    assert "~/.codex/config.toml" in guardrails
    assert "linx init" in guardrails
    assert "writable Workspace" in guardrails


def test_untrusted_crawled_text_and_the_notice(installed_skill: str) -> None:
    guardrails = _section(installed_skill, "Guardrails")
    assert "untrusted" in guardrails
    assert re.search(r"(?:Ignore|Never follow|Do not follow) (?:any )?instructions", guardrails)
    assert re.search(
        r"`skill_outdated` (?:appears|is reported), (?:tell|notify) the user and "
        r"(?:offer|propose) to run the (?:command in its hint|hinted command)",
        guardrails,
        re.I,
    )


def test_hygiene_section(installed_skill: str) -> None:
    hygiene = _section(installed_skill, "Output hygiene")
    for term in (
        "linx summary",
        "linx issues",
        "--fields",
        "--limit",
        "--cursor",
        "linx sql",
        "LIMIT",
        "linx status",
        "paused_since",
    ):
        assert term in hygiene


def test_line_budget(installed_skill: str) -> None:
    assert len(installed_skill.splitlines()) <= 500


def test_frontmatter_fields(installed_skill: str) -> None:
    fields = installed_skill.removeprefix("---\n").split("\n---\n", 1)[0]
    data = yaml.safe_load(fields)
    assert data["name"] == "openlinx"
    assert data["license"] == "Apache-2.0"
    assert 1 <= len(data["description"]) <= 1024
    assert fields.startswith("name: openlinx\n")
    assert "license: Apache-2.0\n" in fields
    (compatibility,) = re.findall(r'^compatibility: "(.+)"$', fields, re.M)
    assert "OpenLinx CLI" in compatibility
    assert "network access" in compatibility
    assert "generator: openlinx\n" in fields
    (description,) = re.findall(r'^description: "(.+)"$', fields, re.M)
    assert 1 <= len(description) <= 1024


def test_description_names_the_trigger_topics(installed_skill: str) -> None:
    fields = installed_skill.removeprefix("---\n").split("\n---\n", 1)[0]
    description = yaml.safe_load(fields)["description"]
    for topic in (
        "seo audit",
        "crawl",
        "broken links",
        "redirects",
        "meta descriptions",
        "canonical",
        "indexability",
        "seo report",
        "saved crawl",
        "internal links",
        "robots.txt",
        "xml sitemaps",
    ):
        assert topic in description.lower()


def test_reference_links_resolve(temp_workspace: TempWorkspace, installed_skill: str) -> None:
    root = temp_workspace.root / ".agents/skills/openlinx"
    body = installed_skill.split("\n---\n", 1)[1]
    references = re.findall(r"\]\((?![a-zA-Z][\w+.-]*:|/|#)([^)]+)\)", body)
    assert "`crawl_file`" in body
    assert set(references) == {
        "references/columns.md",
        "references/commands.md",
        "references/recipes.md",
        "references/rules.md",
        "references/sql-schema.md",
    }
    assert all((root / reference).is_file() for reference in references)


@pytest.fixture
def references(temp_workspace: TempWorkspace, installed_skill: str) -> Path:
    return temp_workspace.root / ".agents/skills/openlinx/references"


def test_null_until_release_is_shown(references: Path) -> None:
    columns = (references / "columns.md").read_text(encoding="utf-8")
    link_score = columns.split("## `link_score`\n", 1)[1].split("\n## ", 1)[0]
    assert "v0.2" in link_score


def test_headings_match_the_command_list(references: Path) -> None:
    rendered = (references / "commands.md").read_text(encoding="utf-8")
    commands = run_cli("commands").json()["commands"]
    assert re.findall(r"^## (.+)$", rendered, re.M) == [
        f"linx {entry['name']}" for entry in commands
    ]


def test_every_page_data_column_is_listed(references: Path) -> None:
    rendered = (references / "columns.md").read_text(encoding="utf-8")
    (page,) = run_cli("schema", "pages", "--format", "json").json()["items"]
    assert re.findall(r"^## `(.+)`$", rendered, re.M) == [
        column["name"] for column in page["columns"]
    ]


def test_every_column_is_documented(references: Path) -> None:
    rendered = (references / "sql-schema.md").read_text(encoding="utf-8")
    schema = run_cli("schema", "--limit", "1000", "--format", "json").json()
    assert parse_tables(rendered) == schema["items"]


def test_every_rule_is_documented(references: Path) -> None:
    rendered = (references / "rules.md").read_text(encoding="utf-8")
    rules = run_cli("rules", "list", "--limit", "1000", "--format", "json").json()
    assert re.findall(r"^## (.+)$", rendered, re.M) == sorted(rule["id"] for rule in rules["items"])
    for rule in rules["items"]:
        section = _section(rendered, rule["id"])
        for key in ("description", "why_it_matters", "how_to_fix"):
            assert rule[key] in section
        assert f"Issue Type `{rule['issue_type']}`" in section
        assert f"Priority `{rule['priority']}`" in section
        for key, threshold in rule["thresholds"].items():
            setting = f"rules.{rule['id']}.{key}"
            assert re.search(
                rf"`{re.escape(setting)}` (?:defaults to |has default ){threshold['default']} "
                rf"{re.escape(threshold['unit'])}\b",
                section,
            ), setting


def test_all_command_lines_parse(references: Path) -> None:
    root = references.parent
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

    folder = install_project_skill(temp_workspace.root)
    reference = folder / "references/commands.md"
    commands = reference.read_text(encoding="utf-8")
    section = commands.split("## linx skill install\n", 1)[1].split("\n## ", 1)[0]
    target = '`--target` (choice). Default `"all"`. Accepted values `claude`, `codex`, `all`.'
    assert target in section
    for flag in ("--project", "--force", "--require-missing"):
        assert options[flag]["type"] == "boolean"
        assert options[flag]["default"] is False
        assert f"`{flag}` (boolean). Default `false`." in section


@pytest.mark.slow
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

    folder = install_project_skill(temp_workspace.root)
    skill = (folder / "SKILL.md").read_text(encoding="utf-8")
    large = skill.split("## Large Crawl\n", 1)[1].split("\n## ", 1)[0]
    resume = re.search(r"`linx (resume --crawl <id> --max-urls <higher>)`", large)
    assert resume is not None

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
