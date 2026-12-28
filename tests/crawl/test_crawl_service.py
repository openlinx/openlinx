"""Verify the Crawl Service applies journal-mode selection and secret redaction."""

import io
import json
import re
import sys
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Connection

from openlinx.clock import SystemClock
from openlinx.crawl.engine.hooks import Pass, PassContext
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import CliReporter, Collected
from openlinx.output.writer import Output
from openlinx.services.crawling import CrawlRequest, plan_crawl, start_crawl
from openlinx.services.hooks import default_hooks, in_process_page_executor
from openlinx.workspace.tables import SecretPolicy
from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.app import GROUPS_TABLE, example_app, tables_with_example
from tests.support.cli import run_cli
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result
from tests.support.crawls import STARTED_AT, crawl_row, query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.filesystem import windows_share
from tests.support.settings import ExampleSettings
from tests.support.workspace import TempWorkspace

HOME_PAGE = Site(routes={"/": Page(body="<p>Home</p>")})


def test_the_journal_mode_setting_reaches_the_crawl_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(HOME_PAGE)
    (temp_workspace.root / "openlinx.toml").write_bytes(b'[store]\njournal_mode = "delete"\n')
    request = CrawlRequest(
        seed=server.url("/"),
        cwd=temp_workspace.root,
        home=temp_workspace.home,
        workspace=None,
        command_argv=["linx", "crawl", server.url("/")],
        flags={},
        secret_flags={},
    )

    result = start_crawl(plan_crawl(request), SystemClock(), Collected(), default_hooks())

    assert crawl_row(result.crawl_file)["journal_mode"] == "delete"


@pytest.mark.parametrize(("journal", "mmap"), [("wal", 268435456), ("delete", 0)])
def test_a_crawl_can_spill_temporary_tables_to_disk(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str, mmap: int
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[store]\njournal_mode = "{journal}"\n', encoding="utf-8"
    )
    server = fixture_site(HOME_PAGE)
    observed: list[tuple[object, ...]] = []

    def settings(connection: Connection) -> tuple[object, ...]:
        return tuple(
            connection.exec_driver_sql(f"PRAGMA {name}").scalar_one()
            for name in ("journal_mode", "temp_store", "cache_size", "mmap_size")
        )

    async def record_settings(context: PassContext) -> None:
        observed.append(await context.writer.run_async(settings))

    hooks = default_hooks()
    hooks = replace(hooks, passes=(*hooks.passes, Pass("record-settings", record_settings)))
    result = crawl_result(server.url("/"), hooks, pages=in_process_page_executor)

    assert result.summary.state == "completed"
    assert observed == [(journal, 1, -65536, mmap)]


def test_the_dns_resolver_hook_reaches_the_crawl(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts
) -> None:
    hosts = fixture_hosts(HOME_PAGE, Site(routes={}))

    result = crawl_result("http://site.test/", resolver=hosts.resolver)

    assert (
        query(result.crawl_file, "SELECT url, fetch_state, status_code FROM urls"),
        [request.path for request in hosts.site.requests],
    ) == ([("http://site.test/", "fetched", 200)], ["/robots.txt", "/"])


def test_a_secret_setting_is_redacted_in_the_recorded_config(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(HOME_PAGE)
    (temp_workspace.root / "openlinx.toml").write_bytes(b'[example]\ntoken = "s3cret"\n')

    result = run_cli("crawl", server.url("/"), app=example_app())
    config = json.loads(crawl_row(Path(result.json()["crawl_file"]))["config"])

    assert config["example"] == {"level": "low", "token": "***"}


@pytest.mark.skipif(sys.platform != "win32", reason="UNC paths are Windows paths")
def test_a_journal_warning_reaches_the_result_and_the_crawl_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(HOME_PAGE)
    share = windows_share(temp_workspace.root)

    result = run_cli("crawl", server.url("/"), "--workspace", str(share)).json()
    stored = json.loads(crawl_row(Path(result["crawl_file"]))["warnings"])

    assert (
        [warning["code"] for warning in result["warnings"]],
        [warning["code"] for warning in stored],
    ) == (["store_wal_unavailable"], ["store_wal_unavailable"])


@pytest.mark.skipif(sys.platform == "win32", reason="a // path would access a real share")
def test_a_detached_crawl_logs_its_start_before_the_journal_warning(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(HOME_PAGE)
    request = _given(temp_workspace, {}, seed=server.url("/"))
    plan = plan_crawl(replace(request, workspace=temp_workspace.root))
    workspace = plan.new_crawl.workspace
    # A leading // on a local Workspace triggers UNC detection on POSIX. Changing
    # only a named Workspace's data path would put it outside its managed root.
    workspace = replace(workspace, data_dir=Path(f"/{workspace.data_dir}"))
    clock, log = SystemClock(), io.BytesIO()

    result = start_crawl(
        replace(plan, new_crawl=replace(plan.new_crawl, workspace=workspace)),
        clock,
        CliReporter(Output(log, log), clock),
        default_hooks(),
        chosen_id="20260927-140312-bbbb",
        reserved_at=STARTED_AT,
        pages=in_process_page_executor,
    )

    lines = [json.loads(line) for line in log.getvalue().splitlines()]
    assert (
        result.summary.state,
        lines[0].get("event"),
        [line["code"] for line in lines if "code" in line],
        [warning.code for warning in result.warnings],
    ) == ("completed", "crawl_started", ["store_wal_unavailable"], ["store_wal_unavailable"])


def test_a_reader_sees_a_page_a_second_after_it_was_recorded_while_another_page_loads(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    pages = {
        "/": FakePage('<a href="/probe">P</a><a href="/slow">S</a>'),
        "/probe": FakePage("<p>P</p>", delay=2),
        "/slow": FakePage("<p>S</p>", delay=10),
    }
    seen: list[tuple[str, str]] = []

    def read_as_another_reader() -> None:
        (crawl_file,) = temp_workspace.home.rglob("*.sqlite")
        seen.extend(query(crawl_file, "SELECT url, fetch_state FROM urls ORDER BY id"))

    fetcher = FakeFetcher(clock, pages, on_answer={"/probe": read_as_another_reader})

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher)

    # The Seed's unit commits one second of the loop's clock after it was submitted, as it
    # would in production, though /slow keeps the clock busy until 10 s.
    assert seen == [
        ("http://site.test/", "fetched"),
        ("http://site.test/probe", "queued"),
        ("http://site.test/slow", "queued"),
    ]


def test_the_result_times_the_crawl_on_its_clock(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    # /a is found only once / has answered, so the two waits add up.
    pages = {"/": FakePage('<a href="/a">A</a>', delay=2), "/a": FakePage("<p>A</p>", delay=3)}

    result = crawl_result("http://site.test/", clock=clock, fetcher=FakeFetcher(clock, pages))

    document = result.to_json()
    assert (document["started_at"], document["ended_at"], document["duration_s"]) == (
        "2026-01-01T00:00:00.000Z",
        "2026-01-01T00:00:05.000Z",
        5.0,
    )


def _given(
    temp_workspace: TempWorkspace,
    flags: dict[str, dict[str, object]],
    *,
    seed: str = "http://site.test/",
    subdomains: bool = False,
    secret_flags: Mapping[str, SecretPolicy] | None = None,
) -> CrawlRequest:
    return CrawlRequest(
        seed=seed,
        cwd=temp_workspace.root,
        home=temp_workspace.home,
        workspace=None,
        command_argv=["linx", "crawl", seed],
        subdomains=subdomains,
        secret_flags=secret_flags or {},
        flags=flags,
    )


def test_a_refused_value_given_with_the_settings_names_its_key(
    temp_workspace: TempWorkspace,
) -> None:
    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"example": {"level": "medium"}}), tables_with_example())

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        "file" in refused.value.diagnostic.details,
    ) == ("invalid_value", 2, "example.level", False)


def test_a_refused_given_value_is_reported_before_a_refused_file_value(
    temp_workspace: TempWorkspace,
) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(b'[example]\nlevel = "medium"\n')

    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"crawl": {"concurrency": 0}}), tables_with_example())

    assert (refused.value.code, refused.value.diagnostic.details.get("key")) == (
        "invalid_value",
        "crawl.concurrency",
    )


@pytest.mark.parametrize("explicit_home", [True, False])
def test_site_settings_take_precedence(
    temp_workspace: TempWorkspace, *, explicit_home: bool
) -> None:
    data = temp_workspace.home / ".openlinx"
    shop = data / "workspaces" / "shop.example.com"
    shop.mkdir(parents=True)
    global_file = data / "openlinx.toml"
    global_file.write_text("[crawl]\nmax_urls = 17\nconcurrency = 2\n", encoding="utf-8")
    site_file = shop / "openlinx.toml"
    request = _given(temp_workspace, {}, seed="https://shop.example.com/")
    if explicit_home:
        request = replace(request, workspace=temp_workspace.home)
    inherited = plan_crawl(request)
    assert (inherited.settings.max_urls, inherited.new_crawl.settings_file) == (17, global_file)

    site_file.write_text("[crawl]\nmax_urls = 23\n", encoding="utf-8")
    configured = plan_crawl(request)
    assert (configured.settings.max_urls, configured.settings.concurrency) == (23, 5)
    assert configured.new_crawl.settings_file == site_file
    assert configured.new_crawl.workspace.root == shop
    assert not (shop / "crawls").exists()


def test_a_table_that_is_not_registered_is_named(temp_workspace: TempWorkspace) -> None:
    plan = plan_crawl(_given(temp_workspace, {}))

    with pytest.raises(
        TypeError,
        match=re.escape(
            "the settings table ExampleSettings is not registered: register it in "
            "openlinx.services.settings.default_tables()"
        ),
    ):
        plan.loaded.table(ExampleSettings)


def test_the_subdomains_shorthand_is_the_subdomains_scope(
    temp_workspace: TempWorkspace,
) -> None:
    plan = plan_crawl(_given(temp_workspace, {}, subdomains=True))

    assert plan.scope.mode == "subdomains"


def test_the_subdomains_shorthand_conflicts_with_a_subfolder_scope(
    temp_workspace: TempWorkspace,
) -> None:
    request = _given(
        temp_workspace,
        {"crawl": {"scope": "subfolder"}},
        seed="http://site.test/blog/",
        subdomains=True,
    )

    with pytest.raises(OpenLinxError) as conflict:
        plan_crawl(request)

    assert (conflict.value.code, conflict.value.diagnostic.details) == (
        "option_conflict",
        {"options": ["--subdomains", "--scope"]},
    )


def test_a_secret_given_to_the_service_is_nowhere_in_the_crawl_file(
    temp_workspace: TempWorkspace,
) -> None:
    seed = "http://site.test/"
    request = replace(
        _given(temp_workspace, {"example": {"token": "s3cret"}}, secret_flags={"--token": True}),
        command_argv=["linx", "crawl", seed, "--token", "s3cret"],
    )
    clock = FakeClock()

    result = start_crawl(
        plan_crawl(request, tables_with_example()),
        clock,
        Collected(),
        default_hooks(),
        fetchers=lambda policy, clock: nullcontext(
            FakeFetcher(clock, {"/": FakePage("<p>Home</p>")})
        ),
    )
    row = crawl_row(result.crawl_file)

    assert ("s3cret" in row["command_argv"], "s3cret" in row["config"]) == (False, False)


@pytest.mark.parametrize("given", [{"concurrency": 5}, {}], ids=["given-leaf", "empty-table"])
def test_a_refused_file_value_beside_a_given_value_stays_a_settings_file_error(
    temp_workspace: TempWorkspace,
    given: dict[str, object],
) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[crawl]\nmax_depth = -1\n")

    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"crawl": given}))

    details = refused.value.diagnostic.details
    assert (
        refused.value.code,
        refused.value.exit_code,
        "file" in details,
        [error["key"] for error in details.get("errors", [])],
    ) == ("settings_invalid", 3, True, ["crawl.max_depth"])


def test_a_crawl_request_names_its_secret_flags(temp_workspace: TempWorkspace) -> None:
    # A caller that forgot them would record a --token given on its command line in the clear.
    with pytest.raises(TypeError, match="secret_flags"):
        CrawlRequest(  # type: ignore[call-arg]
            seed="http://site.test/",
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=["linx", "crawl", "http://site.test/", "--token", "s3cret"],
            flags={},
        )


def test_a_table_given_with_the_settings_that_is_not_registered_names_it(
    temp_workspace: TempWorkspace,
) -> None:
    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"crawl_rules": {"level": "high"}}))

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        "file" in refused.value.diagnostic.details,
    ) == ("invalid_value", 2, "crawl_rules", False)


def test_an_empty_table_given_with_the_settings_that_is_not_registered_names_it(
    temp_workspace: TempWorkspace,
) -> None:
    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"crawl_rules": {}}))

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        "file" in refused.value.diagnostic.details,
    ) == ("invalid_value", 2, "crawl_rules", False)


@pytest.mark.parametrize(
    ("flags", "key"),
    [
        pytest.param({"_case_sensitive": {"level": "high"}}, "_case_sensitive", id="option"),
        pytest.param({"_case_sensitive": {}}, "_case_sensitive", id="empty-option"),
        pytest.param({"_build_sources": {}}, "_build_sources", id="source-option"),
        pytest.param({"CRAWL": {"concurrency": 0}}, "crawl.concurrency", id="uppercase-root"),
        pytest.param(
            {"_case_sensitive": {}, "CRAWL": {"concurrency": 0}},
            "crawl.concurrency",
            id="field-order",
        ),
    ],
)
@pytest.mark.parametrize("file_invalid", [False, True], ids=["no-file", "invalid-file"])
def test_a_service_input_is_validated_as_settings(
    temp_workspace: TempWorkspace,
    flags: dict[str, dict[str, object]],
    key: str,
    file_invalid: bool,
) -> None:
    if file_invalid:
        (temp_workspace.root / "openlinx.toml").write_bytes(b"crawl.max_depth = -1\n")

    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, flags))

    assert (refused.value.code, refused.value.exit_code, refused.value.diagnostic.details) == (
        "invalid_value",
        2,
        {"key": key},
    )


@pytest.mark.parametrize("table", ["crawl", "CRAWL"])
def test_a_service_override_keeps_the_other_file_settings(
    temp_workspace: TempWorkspace, table: str
) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(
        b"[crawl]\nconcurrency = 2\nmax_depth = 3\n"
    )

    plan = plan_crawl(_given(temp_workspace, {table: {"concurrency": 5}}))

    assert (plan.settings.concurrency, plan.settings.max_depth) == (5, 3)


@pytest.mark.parametrize(
    ("flags", "key"),
    [
        ({"crawl_rules": {}}, "crawl_rules"),
        ({"crawl_rules": {}, "crawl": {"concurrency": 0}}, "crawl.concurrency"),
    ],
    ids=["empty-table", "field-order"],
)
def test_an_empty_unregistered_table_is_reported_before_a_refused_file_value(
    temp_workspace: TempWorkspace,
    flags: dict[str, dict[str, object]],
    key: str,
) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(b"[crawl]\nmax_depth = -1\n")

    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, flags))

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        "file" in refused.value.diagnostic.details,
    ) == ("invalid_value", 2, key, False)


@pytest.mark.parametrize(
    ("groups", "expected"),
    [({}, {}), ({"blog": {}}, {"blog": {"level": "low"}})],
    ids=["table", "entry"],
)
def test_a_registered_empty_table_or_entry_keeps_its_defaults(
    temp_workspace: TempWorkspace,
    groups: dict[str, dict[str, object]],
    expected: dict[str, dict[str, str]],
) -> None:
    tables = tables_with_example()
    tables.register("groups", GROUPS_TABLE)

    plan = plan_crawl(
        _given(temp_workspace, {"crawl": {}, "example": {}, "groups": dict(groups)}), tables
    )

    assert (
        plan.settings.concurrency,
        plan.loaded.table(ExampleSettings).level,
        plan.loaded.root.model_dump()["groups"],
    ) == (5, "low", expected)


def test_a_refused_file_value_beside_an_empty_keyed_entry_stays_a_settings_file_error(
    temp_workspace: TempWorkspace,
) -> None:
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_bytes(b'[groups.blog]\nlevel = "medium"\n')
    tables = tables_with_example()
    tables.register("groups", GROUPS_TABLE)

    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"groups": {"blog": {}}}), tables)

    details = refused.value.diagnostic.details
    assert (
        refused.value.code,
        refused.value.exit_code,
        details.get("file"),
        [error["key"] for error in details.get("errors", [])],
    ) == ("settings_invalid", 3, str(settings_file), ["groups.blog.level"])


def test_a_scalar_unregistered_caller_table_names_the_table(
    temp_workspace: TempWorkspace,
) -> None:
    # A caller's malformed table still gets an input error rather than a file error.
    request = replace(_given(temp_workspace, {}), flags={"crawl_rules": "high"})  # type: ignore[dict-item]

    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(request)

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        "file" in refused.value.diagnostic.details,
    ) == ("invalid_value", 2, "crawl_rules", False)


def test_a_refused_sequence_item_names_the_given_setting(
    temp_workspace: TempWorkspace,
) -> None:
    with pytest.raises(OpenLinxError) as refused:
        plan_crawl(_given(temp_workspace, {"crawl": {"exclude": ["/admin", 5]}}))

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        "file" in refused.value.diagnostic.details,
    ) == ("invalid_value", 2, "crawl.exclude", False)
