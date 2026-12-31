"""Verify the crawl Command's inputs, output and recorded results."""

import json
import os
import re
import sys
from multiprocessing.process import BaseProcess
from pathlib import Path

import psutil
import pytest

from openlinx.crawl.pages.parse_pool import worker_count
from openlinx.crawl.settings import CrawlSettings
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.crawling import crawled
from tests.support.crawls import crawl_row, query
from tests.support.settings import (
    TABLE_REQUIRED_REASON,
    UNKNOWN_SETTING_REASON,
    assert_setting_problem,
)
from tests.support.workspace import TempWorkspace

SMALL_SITE = Site(
    routes={
        "/": Page(body='<a href="/a">A</a> <a href="/b">B</a> <a href="/missing">Gone</a>'),
        "/a": Page(body="<p>A</p>"),
        "/b": Page(body="<p>B</p>"),
    }
)
ROBOTS_DOWN = Site(routes={**SMALL_SITE.routes, "/robots.txt": Status(503)})


def test_an_invalid_seed_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://exa mple.test/")
    errors = [error["code"] for error in result.errors()]

    assert (result.exit_code, errors, list(temp_workspace.home.rglob("*.sqlite"))) == (
        2,
        ["invalid_url"],
        [],
    )


def test_a_negative_network_wait_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--network-wait", "-1")

    assert (result.exit_code, [error["code"] for error in result.errors()]) == (
        2,
        ["invalid_value"],
    )


def test_a_negative_network_wait_in_the_settings_file_is_refused(
    temp_workspace: TempWorkspace,
) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[crawl]\nnetwork_wait = -1\n")

    result = run_cli("crawl", "http://site.test/")

    assert (
        result.exit_code,
        [
            (error["code"], problem["key"])
            for error in result.errors()
            for problem in error["details"]["errors"]
        ],
    ) == (3, [("settings_invalid", "crawl.network_wait")])


def test_negative_threshold(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    server = fixture_site(Site(routes={"/": Page(body="<p>A Page.</p>")}))
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_bytes(b"[rules.title-too-long]\nmax_chars = -5\n")

    result = run_cli("crawl", server.url("/"))

    assert server.requests == ()
    assert result.exit_code == 3
    (error,) = result.errors()
    assert error["code"] == "settings_invalid"
    assert error["details"]["errors"][0]["key"] == "rules.title-too-long.max_chars"


def test_settings_from_preview_rule_tables_control_a_new_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(Site({"/": Page(body="<p>Two words</p>")}))
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_bytes(
        b"rules.low-word-count.min_words = 3\n"
        b"rules.url-parameters = {enabled = false}\n"
        b"[rules.h2-missing]\nenabled = true\n"
    )

    result = run_cli("crawl", server.url("/?page=2"))

    assert result.exit_code == 0, result.stderr
    assert [(request.method, request.path) for request in server.requests] == [
        ("GET", "/robots.txt"),
        ("GET", "/?page=2"),
    ]
    file = Path(result.json()["crawl_file"])
    rows = query(
        file,
        "SELECT id, enabled, thresholds FROM rules"
        " WHERE id IN ('h2-missing', 'low-word-count', 'url-parameters') ORDER BY id",
    )
    assert [
        (rule_id, enabled, json.loads(thresholds)) for rule_id, enabled, thresholds in rows
    ] == [
        ("h2-missing", 1, {}),
        ("low-word-count", 1, {"min_words": 3}),
        ("url-parameters", 0, {}),
    ]
    rows = query(
        file,
        "SELECT rule_id, url, detail FROM affected_urls JOIN urls ON id = url_id"
        " WHERE rule_id IN ('h2-missing', 'low-word-count', 'url-parameters') ORDER BY rule_id",
    )
    assert [
        (rule_id, url, None if detail is None else json.loads(detail))
        for rule_id, url, detail in rows
    ] == [
        ("h2-missing", server.url("/?page=2"), None),
        ("low-word-count", server.url("/?page=2"), {"word_count": 2}),
    ]


@pytest.mark.parametrize(
    ("source", "key", "reason"),
    [
        pytest.param(
            "rules.url-parameters = []\n",
            "rules.url-parameters",
            TABLE_REQUIRED_REASON,
            id="wrong-type",
        ),
        pytest.param(
            "[rules.h2-missing.nested]\n",
            "rules.h2-missing.nested",
            UNKNOWN_SETTING_REASON,
            id="nested-empty",
        ),
    ],
)
def test_an_invalid_setting_in_a_preview_rule_table_is_refused_before_http(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    source: str,
    key: str,
    reason: re.Pattern[str],
) -> None:
    server = fixture_site(Site({"/": Page(body="<p>A Page.</p>")}))
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_bytes(source.encode("utf-8"))

    result = run_cli("crawl", server.url("/"))

    assert (result.exit_code, server.requests) == (3, ())
    (error,) = result.errors()
    assert error["code"] == "settings_invalid"
    assert error["details"]["file"] == str(settings_file.resolve())
    (problem,) = error["details"]["errors"]
    assert_setting_problem(problem, key, reason)


def test_a_seed_with_userinfo_is_rejected_with_a_hint_about_auth(
    temp_workspace: TempWorkspace,
) -> None:
    error = run_cli("crawl", "https://alice:s3cret@site.test/").stderr_json_lines()[-1]

    assert (error["code"], error["hint"], "s3cret" in error["message"]) == (
        "invalid_url",
        "Give the URL without them; use --auth user:password to send credentials.",
        False,
    )


def test_the_ways_a_url_is_found_are_an_enumeration() -> None:
    columns = run_cli("schema", "urls").json()["items"][0]["columns"]
    values = next(column["values"] for column in columns if column["name"] == "discovered_via")

    assert values == [
        "seed",
        "hyperlink",
        "canonical",
        "pagination",
        "hreflang",
        "iframe",
        "meta_refresh",
        "http_refresh",
        "image",
        "css",
        "javascript",
        "video",
        "audio",
        "media",
        "amphtml",
        "mobile_alternate",
        "misc",
        "xml_sitemap",
        "sitemap_hreflang",
        "javascript_redirect",
        "redirect",
        "list",
        "sitemap_input",
        "sitemap_index",
    ]


def test_indexes_of_urls() -> None:
    indexes = run_cli("schema", "urls", "--fields", "indexes").json()["items"][0]["indexes"]
    reduced = [
        {key: index[key] for key in ("name", "columns", "unique", "where")} for index in indexes
    ]

    assert [
        expected
        for expected in [
            {
                "name": "urls_crawl_depth_id",
                "columns": ["crawl_depth", "id"],
                "unique": False,
                "where": "fetch_state = 'queued'",
            },
            {"name": "urls_url", "columns": ["url"], "unique": True, "where": None},
        ]
        if expected not in reduced
    ] == []


def test_the_result_counts_a_small_site(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)

    result = run_cli("crawl", server.url("/")).json()

    assert (result["state"], result["urls"], result["pages"], result["status_classes"]) == (
        "completed",
        {"discovered": 4, "fetched": 4, "errors": 0, "skipped": 0, "queued": 0},
        3,
        {"2xx": 3, "3xx": 0, "4xx": 1, "5xx": 0, "other": 0},
    )


def test_the_result_counts_every_status_class(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    links = "".join(
        f'<a href="{path}">L</a>' for path in ("/moved", "/missing", "/down", "/error", "/odd")
    )
    server = fixture_site(
        Site(
            routes={
                "/": Page(body=links),
                "/moved": Status(301),
                "/down": Status(503),
                "/error": Status(500),
                # Outside 200-599, as a misbehaving server or proxy may answer.
                "/odd": Status(999),
            }
        )
    )

    result = run_cli("crawl", server.url("/")).json()

    assert result["status_classes"] == {"2xx": 1, "3xx": 1, "4xx": 1, "5xx": 2, "other": 1}


def test_a_completed_crawl_exits_with_code_0(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)

    result = run_cli("crawl", server.url("/"))

    assert (result.exit_code, result.json()["state"]) == (0, "completed")


def test_a_foreground_crawl_records_and_reports_links(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/next">Next</a>'),
                "/next": Page(body="<title>Next</title>"),
            }
        )
    )
    created = run_cli("crawl", site.url("/"))
    assert created.exit_code == 0, created.stderr
    result = created.json()
    file = Path(result["crawl_file"])
    first = next(line for line in created.stderr_json_lines() if "event" in line)
    status = run_cli("status", "--crawl", str(file))
    summary = run_cli("summary", "--crawl", str(file))
    sql = run_cli("sql", "SELECT crawl_mode FROM crawl", "--crawl", str(file))
    for reply in (status, summary, sql):
        assert reply.exit_code == 0, reply.stderr

    assert result["state"] == "completed"
    assert first["event"] == "crawl_started"
    assert query(file, "SELECT url, fetch_state FROM urls ORDER BY url") == [
        (site.url("/"), "fetched"),
        (site.url("/next"), "fetched"),
    ]
    assert (
        result["crawl_mode"],
        first["data"]["crawl_mode"],
        crawl_row(file)["crawl_mode"],
        status.json()["crawl_mode"],
        summary.json()["crawl"]["crawl_mode"],
        sql.json()["rows"],
    ) == ("links", "links", "links", "links", "links", [["links"]])


def test_crawl_help_names_all_three_modes(shop: Path) -> None:
    help_reply = run_cli("crawl", "--help")
    commands_reply = run_cli("commands")
    assert help_reply.exit_code == 0, help_reply.stderr
    assert commands_reply.exit_code == 0, commands_reply.stderr
    crawl = next(entry for entry in commands_reply.json()["commands"] if entry["name"] == "crawl")

    for mode in ("Follow links", "List mode", "Sitemap mode"):
        assert mode in crawl["description"]
        assert mode.encode() in help_reply.stdout
    assert b"--list" in help_reply.stdout
    assert b"--sitemap" in help_reply.stdout
    assert [(argument["name"], argument["required"]) for argument in crawl["arguments"]] == [
        ("url", False)
    ]
    options = {option["name"]: option for option in crawl["options"]}
    assert (options["--list"]["type"], options["--list"]["required"]) == ("path", False)
    sitemap = options["--sitemap"]
    assert (sitemap["type"], sitemap["required"], sitemap["multiple"]) == ("string", False, True)

    created = run_cli("init")
    assert created.exit_code == 0, created.stderr
    settings = (shop / "openlinx.toml").read_text(encoding="utf-8").splitlines()
    depth = settings[settings.index("# max_depth =") - 1]
    for guidance in (options["--max-depth"]["description"], depth):
        assert all(
            term in guidance for term in ("Follow links", "unlimited", "List", "Sitemap", "0")
        ), guidance


def test_crawl_requires_an_input(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl")

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["usage_error"]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


def test_the_result_has_the_fields_of_a_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)

    result = run_cli("crawl", server.base_url).json()

    assert (
        list(result),
        result["crawl_mode"],
        result["seed"],
        result["seed_count"],
        result["section_crawl"],
        result["duration_s"] >= 0,
    ) == (
        [
            "crawl_id",
            "state",
            "stop_reason",
            "crawl_mode",
            "seed",
            "seed_count",
            "section_crawl",
            "started_at",
            "ended_at",
            "duration_s",
            "urls",
            "pages",
            "status_classes",
            "crawl_file",
            "warnings",
        ],
        "links",
        server.base_url,
        1,
        False,
        True,
    )


def test_the_crawl_command_prints_one_document() -> None:
    entry = next(c for c in run_cli("commands").json()["commands"] if c["name"] == "crawl")

    assert entry["output"] == "document"


def test_in_process_crawl_reports_no_parse_workers(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)

    result = run_cli("crawl", server.url("/"), "--in-process")
    assert result.exit_code == 0, result.stderr
    first = next(line for line in result.stderr_json_lines() if "event" in line)

    assert (first["event"], first["data"]) == (
        "crawl_started",
        {
            "crawl_id": result.json()["crawl_id"],
            "crawl_mode": "links",
            "seed_count": 1,
            "crawl_file": result.json()["crawl_file"],
            "parse_workers": 0,
        },
    )
    file = Path(result.json()["crawl_file"])
    assert query(file, "SELECT url_path FROM pages ORDER BY url_path") == [("/",), ("/a",), ("/b",)]


def test_the_number_of_parse_workers_is_reported(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = fixture_site(SMALL_SITE)
    physical = psutil.cpu_count(logical=False)
    logical = os.cpu_count()
    available: int | None = None
    if sys.version_info >= (3, 13):
        available = os.process_cpu_count()
    expected = worker_count(
        physical=physical,
        logical=logical,
        available=available,
        platform=sys.platform,
        version=(sys.version_info.major, sys.version_info.minor),
    )
    worker_pids: set[int] = set()
    start = BaseProcess.start

    def observe_start(process: BaseProcess) -> None:
        start(process)
        if re.fullmatch(r"parse-worker-[0-9]+", process.name):
            assert process.pid is not None
            worker_pids.add(process.pid)

    monkeypatch.setattr(BaseProcess, "start", observe_start)

    result = run_cli("crawl", site.url("/"))

    assert result.exit_code == 0, result.stderr
    counts = [
        line["data"]["parse_workers"]
        for line in result.stderr_json_lines()
        if line.get("event") == "crawl_started"
    ]
    assert counts == [expected]
    assert len(worker_pids) == expected
    assert os.getpid() not in worker_pids
    file = Path(result.json()["crawl_file"])
    assert query(file, "SELECT url_path FROM pages ORDER BY url_path") == [("/",), ("/a",), ("/b",)]


def test_pages_are_parsed_in_worker_processes_on_windows(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/about">About</a>'),
                "/about": Page(body="<p>About</p>"),
            }
        )
    )

    result = run_cli_process(
        "crawl",
        server.url("/"),
        "--workspace",
        str(temp_workspace.root),
        timeout=CRAWL_PROCESS_TIMEOUT,
    )

    assert result.exit_code == 0, result.stderr
    started = next(line for line in result.stderr_json_lines() if "event" in line)
    assert started["event"] == "crawl_started"
    assert started["data"]["parse_workers"] >= 1
    file = Path(result.json()["crawl_file"])
    assert crawl_row(file)["state"] == "completed"
    assert query(
        file,
        "SELECT urls.url, urls.parsed, urls.parse_error FROM pages "
        "JOIN urls ON urls.id = pages.url_id ORDER BY urls.url",
    ) == [(server.url("/"), 1, None), (server.url("/about"), 1, None)]


def test_every_stderr_line_is_an_event_or_a_diagnostic(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(ROBOTS_DOWN)

    result = run_cli("crawl", server.url("/"))

    assert (result.stray_stderr_lines(), bool(result.stderr)) == ([], True)


def test_a_warning_is_written_as_a_diagnostic(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(ROBOTS_DOWN)

    lines = run_cli("crawl", server.url("/")).stderr_json_lines()

    assert [line["level"] for line in lines if line.get("code") == "robots_unreachable"] == [
        "warning"
    ]


def test_the_recorded_config_holds_every_registered_crawl_setting(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)

    config = json.loads(crawl_row(crawled(server.url("/")))["config"])

    # A Crawl with no flags and no settings file records the fields' defaults.
    assert config["crawl"] == CrawlSettings.model_validate({}).model_dump(mode="json")


def test_openlinx_toml_sets_a_crawl_setting(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[crawl]\nconcurrency = 2\n")

    config = json.loads(crawl_row(crawled(server.url("/")))["config"])

    assert config["crawl"]["concurrency"] == 2


def test_a_rule_setting_is_recorded_by_its_rule_id(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[rules.title-too-long]\nmax_chars = 70\n")

    config = json.loads(crawl_row(crawled(server.url("/")))["config"])

    assert config["rules"]["title-too-long"] == {"max_chars": 70, "enabled": True}


def test_a_flag_overrides_openlinx_toml(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[crawl]\nconcurrency = 2\n")

    config = json.loads(crawl_row(crawled(server.url("/"), "--concurrency", "3"))["config"])

    assert config["crawl"]["concurrency"] == 3


def test_an_invalid_exclude_pattern_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--exclude", "(")
    error = result.stderr_json_lines()[-1]

    assert (
        result.exit_code,
        error["code"],
        error["details"],
        list(temp_workspace.home.rglob("*.sqlite")),
    ) == (2, "invalid_pattern", {"pattern": "("}, [])


@pytest.mark.parametrize(
    ("flag", "value", "key"),
    [
        ("--concurrency", "0", "crawl.concurrency"),
        # Refused by its own check, not by Click's bounds.
        ("--rate", "-1", "crawl.rate"),
        ("--format", "xml", None),
    ],
)
def test_a_refused_flag_names_its_setting(
    temp_workspace: TempWorkspace, flag: str, value: str, key: str | None
) -> None:
    result = run_cli("crawl", "site.test", flag, value)
    error = result.stderr_json_lines()[-1]

    assert (result.exit_code, error["code"], error["details"].get("key")) == (
        2,
        "invalid_value",
        key,
    )


def test_a_concurrency_above_50_in_the_settings_file_is_refused(
    temp_workspace: TempWorkspace,
) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[crawl]\nconcurrency = 51\n")

    result = run_cli("crawl", "http://site.test/")
    errors = [error["code"] for error in result.errors()]

    assert (result.exit_code, errors) == (3, ["settings_invalid"])


def test_no_check_external_records_an_external_url_as_skipped(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # Requested, other.test would reach the network guard, which fails the test.
    server = fixture_site(Site(routes={"/": Page(body='<a href="http://other.test/">O</a>')}))

    crawl_file = crawled(server.url("/"), "--no-check-external")

    assert query(
        crawl_file,
        "SELECT fetch_state, skip_reason FROM urls WHERE url = ?",
        ["http://other.test/"],
    ) == [("skipped", "external_not_checked")]


def test_the_subdomains_shorthand_conflicts_with_a_subfolder_scope(
    temp_workspace: TempWorkspace,
) -> None:
    result = run_cli("crawl", "http://site.test/blog/", "--subdomains", "--scope", "subfolder")
    errors = [error["code"] for error in result.errors()]

    assert (result.exit_code, errors, list(temp_workspace.home.rglob("*.sqlite"))) == (
        2,
        ["option_conflict"],
        [],
    )


def test_the_subdomains_shorthand_is_the_subdomains_scope(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(SMALL_SITE)

    config = json.loads(crawl_row(crawled(server.url("/"), "--subdomains"))["config"])

    assert config["crawl"]["scope"] == "subdomains"


def test_a_seed_without_its_trailing_slash_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/blog", "--scope", "subfolder")

    assert (
        result.exit_code,
        [
            (
                error["code"],
                error["details"]["suggested_seed"],
                "http://site.test/blog/ " in error["hint"],
            )
            for error in result.errors()
        ],
    ) == (2, [("subfolder_is_root", "http://site.test/blog/", True)])


def test_a_root_seed_with_a_subfolder_scope_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--scope", "subfolder")

    assert (
        result.exit_code,
        [
            (
                error["code"],
                error["details"]["suggested_seed"],
                "--scope subfolder" in error["hint"],
            )
            for error in result.errors()
        ],
        list(temp_workspace.home.rglob("*.sqlite")),
    ) == (2, [("subfolder_is_root", None, True)], [])


def test_an_invalid_pattern_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--include", "(")

    assert (
        result.exit_code,
        [(error["code"], "--include" in error["hint"]) for error in result.errors()],
        list(temp_workspace.home.rglob("*.sqlite")),
    ) == (2, [("invalid_pattern", True)], [])


@pytest.mark.parametrize("key", ["include", "exclude"])
@pytest.mark.parametrize("entry", ["option", "workspace"])
@pytest.mark.parametrize("launch", [(), ("--detach",)], ids=["foreground", "detached"])
@pytest.mark.parametrize(
    ("pattern", "reason"),
    [
        (
            "a{4294967296}",
            r"\b(?:repeat|repetition) (?:number|count|(?:upper )?bound|limit)\b"
            r".*\b(?:too (?:large|high)|exceeds the (?:supported )?maximum)\b",
        ),
        (
            "(" * 1000 + "a" + ")" * 1000,
            r"\b(?:recursion depth|nesting depth|nested groups)\b",
        ),
    ],
    ids=["repetition", "nesting"],
)
def test_a_scope_pattern_beyond_the_regex_limits_is_rejected(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    key: str,
    entry: str,
    launch: tuple[str, ...],
    pattern: str,
    reason: str,
) -> None:
    server = fixture_site(SMALL_SITE)
    flags: tuple[str, ...]
    if entry == "workspace":
        (temp_workspace.root / "openlinx.toml").write_text(
            f"[crawl]\n{key} = [{json.dumps(pattern)}]\n", encoding="utf-8"
        )
        flags = ()
    else:
        flags = (f"--{key}", pattern)

    result = run_cli_process("crawl", server.url("/"), *flags, *launch)

    assert result.exit_code == 2, result.stderr
    (error,) = result.stderr_json_lines()
    assert (error["level"], error["code"], error["details"]) == (
        "error",
        "invalid_pattern",
        {"pattern": pattern},
    )
    assert f"--{key}" in error["hint"]
    assert re.search(reason, error["message"], re.IGNORECASE), error["message"]
    assert (result.stdout, server.requests) == (b"", ())
    assert list(temp_workspace.home.rglob("*.sqlite")) == []
    assert list(temp_workspace.home.rglob("*.log")) == []


def test_a_scope_pattern_with_a_valid_repetition_is_applied(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/aa/": Page(body='<a href="/aaa/">Excluded</a>'),
                "/aaa/": Page(body="<p>Excluded</p>"),
            }
        )
    )
    result = run_cli_process(
        "crawl", server.url("/aa/"), "--include", "/a{2,3}/", "--exclude", "/a{3}/", "--in-process"
    )

    assert result.exit_code == 0, result.stderr
    assert [request.path for request in server.requests] == ["/robots.txt", "/aa/"]
    assert query(
        Path(result.json()["crawl_file"]), "SELECT fetch_state, skip_reason FROM urls ORDER BY id"
    ) == [("fetched", None), ("skipped", "excluded")]


def test_a_seed_outside_the_scope_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--exclude", "site")

    assert (
        result.exit_code,
        [error["code"] for error in result.errors()],
        list(temp_workspace.home.rglob("*.sqlite")),
    ) == (2, ["seed_out_of_scope"], [])


def test_an_overlong_seed_reports_the_url_limit_before_patterns(
    temp_workspace: TempWorkspace,
) -> None:
    seed = "http://site.test/".ljust(2001, "a")
    result = run_cli("crawl", seed)

    assert result.exit_code == 2
    (error,) = result.errors()
    assert error["code"] == "seed_out_of_scope"
    reason = f"{error['message']} {error['hint']}"
    limit = r"2,?000[ -]characters?\b"
    assert re.search(
        rf"\b(?:Seed|URL) (?:exceeds (?:the )?|is longer than |has more than ){limit}"
        rf"|\b(?:Seed|URL) is too long\b.*?\b(?:at most|up to|maximum of) {limit}",
        reason,
        re.I,
    ), reason
    assert "--include" not in reason
    assert not list(temp_workspace.home.rglob("*.sqlite"))


def test_a_seed_that_matches_no_include_pattern_is_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--include", "/blog/")

    assert (
        result.exit_code,
        [(error["code"], "--include" in error["message"]) for error in result.errors()],
    ) == (2, [("seed_out_of_scope", True)])


def test_a_subfolder_crawl_is_a_section_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(Site(routes={"/blog/": Page(body="<p>Blog</p>")}))

    result = run_cli("crawl", server.url("/blog/"), "--scope", "subfolder")

    assert (result.exit_code, result.json()["section_crawl"]) == (0, True)
