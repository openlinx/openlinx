"""Exercise the release-facing Skill script in fresh destinations."""

import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from openlinx.services.schema import describe_schema
from openlinx.services.schema_doc import parse_tables, render_tables
from openlinx.skill.generate import render_skill
from openlinx.skill.stamp import read_stamp
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.workspace import TempWorkspace

_ROOT = Path(__file__).resolve().parents[1]


def _generate(destination: Path, cwd: Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(_ROOT / "scripts/generate_skill.py"), str(destination)],
        cwd=cwd,
        env={**os.environ, "HOME": str(cwd), "USERPROFILE": str(cwd)},
        capture_output=True,
        check=False,
        timeout=30,
    )


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _command_items(*args: str) -> list[dict[str, Any]]:
    result = run_cli(*args)
    assert result.exit_code == 0, result.stderr
    return list(result.json()["items"])


def test_generation_uses_current_metadata_and_is_deterministic(tmp_path: Path) -> None:
    left, right = (tmp_path / name for name in ("home-alice", "home-bob"))
    left.mkdir()
    right.mkdir()
    (right / "openlinx.toml").write_text("[rules.title-missing]\nenabled = false\n", "utf-8")
    first, second = left / "openlinx", right / "openlinx"
    for destination in (first, second):
        result = _generate(destination, destination.parent)
        assert result.returncode == 0, result.stderr.decode("utf-8")

    files = _tree(first)
    assert files.keys() == {
        "SKILL.md",
        "references/commands.md",
        "references/columns.md",
        "references/rules.md",
        "references/sql-schema.md",
        "references/recipes.md",
    }
    assert files == _tree(second)
    for content in files.values():
        assert b"\r" not in content
        assert b"home-alice" not in content
        assert not content.startswith(b"\xef\xbb\xbf")

    version = run_cli("--version").stdout.decode("utf-8").split()[1]
    skill = files["SKILL.md"].decode("utf-8")
    assert "name: openlinx\n" in skill
    assert f'  version: "{version}"\n' in skill
    _, _, body = skill.split("---\n", 2)
    assert f"Generated for `OpenLinx {version}`." in body
    assert "If the CLI is older, ask the user to upgrade it" in body
    assert "If the CLI is newer, run `linx skill install`" in body
    assert f'uv tool install --python 3.14 "openlinx=={version}"' in body

    commands = run_cli("commands").json()["commands"]
    rendered = files["references/commands.md"].decode("utf-8").splitlines()
    assert [line for line in rendered if line.startswith("## ")] == [
        f"## linx {entry['name']}" for entry in commands
    ]
    rules = _command_items("rules", "list", "--limit", "1000")
    rendered = files["references/rules.md"].decode("utf-8").splitlines()
    assert [line for line in rendered if line.startswith("## ")] == [
        f"## {rule['id']}" for rule in sorted(rules, key=lambda rule: rule["id"])
    ]

    schema = _command_items("schema", "--limit", "1000")
    assert parse_tables(files["references/sql-schema.md"].decode("utf-8")) == schema
    assert parse_tables(render_tables(schema)) == schema
    assert parse_tables(render_tables(schema, compact=True)) == schema
    columns = next(table["columns"] for table in schema if table["name"] == "pages")
    rendered = files["references/columns.md"].decode("utf-8").splitlines()
    assert [line for line in rendered if line.startswith("## ")] == [
        f"## `{column['name']}`" for column in columns
    ]


def test_recipe_finds_an_exact_query_parameter(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(
                    body=(
                        '<a href="/p?id=7">Only</a> <a href="/p?id=7&amp;lang=ru">First</a> '
                        '<a href="/p?lang=en&amp;id=7">Last</a> '
                        '<a href="/p?id=8&amp;id=7&amp;x=1">Repeated</a> '
                        '<a href="/p?id=70">Other value</a> <a href="/p?grid=7">Other name</a> '
                        '<a href="/p?q=x%26id=7">Encoded ampersand</a>'
                    )
                ),
                "/p": Page(body="<title>Kettle</title>"),
            }
        )
    )
    crawl = run_cli("crawl", site.url("/"))
    assert crawl.exit_code == 0, crawl.stderr
    assert crawl.json()["state"] == "completed"

    destination = temp_workspace.root / "generated"
    generated = _generate(destination, temp_workspace.root)
    assert generated.returncode == 0, generated.stderr
    recipes = (destination / "references" / "recipes.md").read_text(encoding="utf-8")
    section = re.search(r"^## Pages with an exact query parameter\n([^#]+)", recipes, re.MULTILINE)
    assert section is not None
    query = re.search(r"```sql\n(.*?)\n```", section[1], re.DOTALL)
    assert query is not None

    result = run_cli("sql", query[1], "--crawl", crawl.json()["crawl_id"])
    assert result.exit_code == 0, result.stderr
    assert result.json()["rows"] == [
        [site.url("/p?id=7")],
        [site.url("/p?id=7&lang=ru")],
        [site.url("/p?id=8&id=7&x=1")],
        [site.url("/p?lang=en&id=7")],
    ]


def _workflow_command(name: str, *options: str) -> dict[str, Any]:
    option_types = {"--crawl": "string", "--detach": "boolean", "--max-urls": "integer"}
    return {
        "name": name,
        "description": "",
        "output": "document",
        "formats": ["json"],
        "arguments": [],
        "options": [
            {
                "name": option,
                "short": None,
                "type": option_types[option],
                "multiple": False,
                "default": None,
                "choices": None,
                "min": None,
                "max": None,
                "description": "",
            }
            for option in options
        ],
    }


@pytest.mark.parametrize(
    ("controls", "pause_field", "polling", "pause_advice"),
    [
        (("stop",), True, False, None),
        (("status", "stop"), False, True, None),
        (("status", "stop", "resume"), False, True, None),
        (("status", "stop"), True, True, "Let it wait."),
        (("status", "resume"), True, True, "Let it wait."),
        (("status", "stop", "resume"), True, True, "Let it wait, or stop it and resume it later."),
    ],
    ids=["no-status", "status-and-stop", "no-pause-field", "no-resume", "no-stop", "full"],
)
def test_status_guidance_uses_only_available_capabilities(
    controls: tuple[str, ...], pause_field: bool, polling: bool, pause_advice: str | None
) -> None:
    skill = _render_workflow(controls, pause_field=pause_field)

    assert ("Poll `linx status` for counters while a Crawl runs." in skill) is polling
    assert "## Large Crawl" not in skill
    hygiene = skill.split("## Output hygiene\n", 1)[1].split("\n## References\n", 1)[0]
    if pause_advice is None:
        assert "`paused_since`" not in hygiene
        assert "resume" not in hygiene
    else:
        assert "`paused_since` in Status means the Crawl is waiting for the network." in hygiene
        assert f"  {pause_advice}\n" in hygiene


def _render_workflow(controls: tuple[str, ...], *, pause_field: bool, detach: bool = False) -> str:
    schema = describe_schema()
    commands = [_workflow_command(name, "--crawl") for name in controls]
    commands.extend((_workflow_command("issues", "--crawl"), _workflow_command("sql", "--crawl")))
    if detach:
        commands.append(_workflow_command("crawl", "--detach", "--max-urls"))
    run_table = next(table for table in schema.tables if table["name"] == "crawl_runs")
    columns = [column for column in run_table["columns"] if column["name"] != "paused_since"]
    if pause_field:
        columns.append(
            {
                "name": "paused_since",
                "type": "TEXT",
                "description": "When network pause began.",
                "nullable": True,
                "primary_key": False,
                "references": None,
                "format": "timestamp",
                "values": None,
            }
        )
    tables = [
        {**table, "columns": columns} if table["name"] == "crawl_runs" else table
        for table in schema.tables
    ]
    return render_skill(commands, schema=replace(schema, tables=tables))["SKILL.md"].decode("utf-8")


def test_large_crawl_guidance_preserves_the_full_workflow() -> None:
    skill = _render_workflow(("status", "stop", "resume"), pause_field=True, detach=True)

    large = skill.split("## Large Crawl\n", 1)[1].split("\n## Section Crawl check\n", 1)[0]
    assert re.findall(r"`(linx [^`]+)`", large) == [
        "linx crawl <url> --detach --max-urls N",
        "linx crawl <url> --detach",
        "linx status --crawl <id>",
        "linx issues --crawl <id> --fields rule_id,priority,affected_count --limit 20",
        "linx sql 'SELECT COUNT(*) AS pages FROM pages' --crawl <id>",
        "linx stop --crawl <id>",
        "linx resume --crawl <id>",
    ]
    assert "poll `linx status --crawl <id>`" in large
    assert "with a null stop reason means the Crawl exhausted its frontier." in large


def test_script_output_equals_the_installed_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    recipe_tree = tmp_path / "generated"
    result = _generate(recipe_tree, tmp_path)
    assert result.returncode == 0, result.stderr

    installed = run_cli("skill", "install", "--target", "claude")
    assert installed.exit_code == 0, installed.stderr
    destination = tmp_path / ".claude/skills/openlinx"
    assert (destination / "SKILL.md").is_file()
    files = _tree(destination)
    assert files == _tree(recipe_tree)
    for name, content in files.items():
        assert content.endswith(b"\n"), name
        assert not content.endswith(b"\n\n"), name


def test_regeneration_replaces_generated_copy_and_keeps_foreign_folder(tmp_path: Path) -> None:
    target = tmp_path / "openlinx"
    result = _generate(target, tmp_path)
    assert result.returncode == 0, result.stderr.decode("utf-8")
    expected = _tree(target)
    (target / "SKILL.md").write_bytes(
        b"---\nmetadata: {generator: openlinx, version: '0.0.1'}\n---\n"
    )
    (target / "stale.md").write_bytes(b"old generated content")

    result = _generate(target, tmp_path)

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert _tree(target) == expected
    foreign = tmp_path / "notes"
    foreign.mkdir()
    (foreign / "SKILL.md").write_bytes(b"hand-made Skill")
    result = _generate(foreign, tmp_path)

    assert result.returncode == 1
    assert str(foreign) in result.stderr.decode("utf-8")
    assert _tree(foreign) == {"SKILL.md": b"hand-made Skill"}


@pytest.mark.parametrize(
    "metadata",
    [
        b'  generator: openlinx\n    manual\n  version: "0.0.1"\n',
        b"  generator: openlinx\n  version: 0.0.1\n    local\n",
        b"  generator: openlinx\n  version: 0.0\n",
    ],
    ids=["generator-continuation", "version-continuation", "numeric-version"],
)
def test_generation_refuses_ambiguous_owner(tmp_path: Path, metadata: bytes) -> None:
    foreign = tmp_path / "existing"
    foreign.mkdir()
    (foreign / "SKILL.md").write_bytes(b"---\nmetadata:\n" + metadata + b"---\nManual content\n")
    (foreign / "notes.md").write_bytes(b"Keep local edits\r\n")
    previous = _tree(foreign)

    result = _generate(foreign, tmp_path)

    assert _tree(foreign) == previous
    assert result.returncode == 1
    assert result.stdout == b""
    assert str(foreign) in result.stderr.decode("utf-8")


@pytest.mark.parametrize(
    ("frontmatter", "expected"),
    [
        (b"---\nmetadata:\n  generator: openlinx\n  version: '0.2.0.dev1'\n---\n", "0.2.0.dev1"),
        (
            b'\xef\xbb\xbf---\r\nmetadata: {generator: openlinx, version: "0.2.0"}\r\n---\r\n',
            "0.2.0",
        ),
        (b"---\nmetadata: {generator: openlinx, version: invalid}\n---\n", None),
        (b"metadata: {generator: openlinx, version: '0.2.0'}\n", None),
        (
            b"---\ndescription: "
            + b"a" * 4096
            + b"\nmetadata: {generator: openlinx, version: '0.2.0'}\n---\n",
            None,
        ),
    ],
)
def test_stamp_reads_only_bounded_frontmatter(
    tmp_path: Path, frontmatter: bytes, expected: str | None
) -> None:
    (tmp_path / "SKILL.md").write_bytes(frontmatter)

    version = read_stamp(tmp_path)

    assert (str(version) if version is not None else None) == expected


def test_large_crawl_shows_workspace_budget_before_launch() -> None:
    skill = _render_workflow(("status", "stop", "resume"), pause_field=False, detach=True)
    large = skill.split("## Large Crawl\n", 1)[1].split("\n## Section Crawl check\n", 1)[0]
    assert "Workspace sets `max_urls = 100`" in large
    assert "pass `--max-urls 500`" in large
    assert "Stop the search at the home directory" in large
    assert "`~/.openlinx/openlinx.toml`" in large
    assert "Before launch, tell the user" in large
    assert "may stop after 100 URL requests" in large
    assert "With no configured limit, omit `--max-urls`" in large
    assert "Check the final `state` and `stop_reason`" in large
    assert "`stopped` with `max_urls` means the Crawl stopped at the budget" in large
