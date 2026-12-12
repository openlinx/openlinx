"""Exercise declared secret forms through Crawl creation and real metadata recording."""

import json
from pathlib import Path

import pytest

from openlinx.store.records import SecretNames
from openlinx.workspace.tables import SecretPolicy
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row, create_any_crawl, query
from tests.support.workspace import TempWorkspace


def test_harmless_headers_survive_recording_beside_secrets(temp_workspace: TempWorkspace) -> None:
    headers = ["X-Env: staging", "x-ToKeN: abc123", "X-Env: audit"]
    crawl = create_any_crawl(
        temp_workspace,
        command_argv=[
            "linx",
            "crawl",
            "http://site.test/",
            "--header",
            "X-Env: staging",
            "--header",
            "x-ToKeN: abc123",
            "--header",
            "X-Env: audit",
        ],
        config={"crawl": {"header": headers}},
        secret_names=SecretNames(flags={"--header": "header"}, settings={"crawl.header": "header"}),
    )
    row = crawl_row(crawl.path)

    assert json.loads(row["config"]) == {
        "crawl": {"header": ["X-Env: staging", "x-ToKeN: ***", "X-Env: audit"]}
    }
    assert json.loads(row["command_argv"]) == [
        "linx",
        "crawl",
        "http://site.test/",
        "--header",
        "X-Env: staging",
        "--header",
        "x-ToKeN: ***",
        "--header",
        "X-Env: audit",
    ]
    assert headers == ["X-Env: staging", "x-ToKeN: abc123", "X-Env: audit"]
    assert b"abc123" not in crawl.path.read_bytes()


def test_a_cookie_header_keeps_its_name_and_hides_its_value(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(
        temp_workspace,
        command_argv=["linx", "crawl", "http://site.test/", "--header", "Cookie: session=abc123"],
        config={"crawl": {"header": ["Cookie: session=abc123"]}},
        secret_names=SecretNames(flags={"--header": "header"}, settings={"crawl.header": "header"}),
    )
    row = crawl_row(crawl.path)

    assert json.loads(row["config"]) == {"crawl": {"header": ["Cookie: ***"]}}
    assert json.loads(row["command_argv"]) == [
        "linx",
        "crawl",
        "http://site.test/",
        "--header",
        "Cookie: ***",
    ]
    assert b"abc123" not in crawl.path.read_bytes()


@pytest.mark.parametrize(
    ("option", "user_agent", "root_prefix"),
    [("--header", "--header", ()), ("--auth", "--auth", ("--",)), ("--auth", "--", ())],
)
def test_cli_records_only_the_values_of_actual_secret_options(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    option: str,
    user_agent: str,
    root_prefix: tuple[str, ...],
) -> None:
    seed = fixture_site(Site({"/": Page(body="<title>Home</title>")})).url("/")
    marker = "synthetic-redaction-witness"
    secret = f"Cookie: sid={marker}" if option == "--header" else f"robot:{marker}"
    recorded = "Cookie: ***" if option == "--header" else "***"
    result = run_cli(
        *root_prefix,
        "crawl",
        "--in-process",
        "--user-agent",
        user_agent,
        option,
        secret,
        "--header=X-Env: staging",
        "--header",
        f"x-ToKeN: {marker}",
        "--header=X-Env: audit",
        f"--header=Cookie: sid={marker}",
        "--",
        seed,
    )
    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    expected_argv = [
        "linx",
        *root_prefix,
        "crawl",
        "--in-process",
        "--user-agent",
        user_agent,
        option,
        recorded,
        "--header=X-Env: staging",
        "--header",
        "x-ToKeN: ***",
        "--header=X-Env: audit",
        "--header=Cookie: ***",
        "--",
        seed,
    ]
    row = crawl_row(file)
    [(run_argv,)] = query(file, "SELECT command_argv FROM crawl_runs")
    config = json.loads(row["config"])["crawl"]
    expected_headers = ["X-Env: staging", "x-ToKeN: ***", "X-Env: audit", "Cookie: ***"]
    if option == "--header":
        expected_headers.insert(0, "Cookie: ***")
    assert (config["user_agent"], config["auth"], config["header"]) == (
        user_agent,
        "***" if option == "--auth" else None,
        expected_headers,
    )
    artifacts = [file, file.with_name(f"{file.name}-wal")]
    assert (
        marker in row["command_argv"],
        marker in run_argv,
        any(
            marker.encode() in artifact.read_bytes() for artifact in artifacts if artifact.exists()
        ),
    ) == (False, False, False)
    assert (json.loads(row["command_argv"]), json.loads(run_argv)) == (expected_argv, expected_argv)


@pytest.mark.parametrize(
    ("policy", "value", "expected"),
    [
        ("whole", "http://ann:s3cret@proxy.test:8080", "***"),
        ("whole", "alice:s3cret", "***"),
        (
            "url",
            "http://proxy.test:8080/path?mode=a#here",
            "http://proxy.test:8080/path?mode=a#here",
        ),
        ("url", "http://ann:s3cret@proxy.test:8080/path", "http://ann:***@proxy.test:8080/path"),
        ("url", "http://ann@proxy.test:8080", "http://ann@proxy.test:8080"),
        ("url", "http://[ann:s3cret@proxy.test", "***"),
        ("url", "not-a-url", "***"),
        ("url", "http://proxy.test:bad", "***"),
        ("url", "http://proxy.test:99999", "***"),
        ("url", "http:///missing-host", "***"),
        ("url", "http://bad host:8080", "***"),
        (True, "http://ann:s3cret@proxy.test:8080", "http://ann:***@proxy.test:8080"),
        (True, "http://proxy.test:8080", "***"),
        (False, "http://proxy.test:8080", "http://proxy.test:8080"),
        ("header", "aUtHoRiZaTiOn: Bearer abc123", "aUtHoRiZaTiOn: ***"),
        ("header", "Proxy-Authorization: Basic dTpwdw==", "Proxy-Authorization: ***"),
        ("header", "X-Secret: abc123", "X-Secret: ***"),
        ("header", "X-Api-Key: abc123", "X-Api-Key: ***"),
        ("header", "X-Password: abc123", "X-Password: ***"),
        ("header", "cOoKiE: sid=abc123", "cOoKiE: ***"),
        ("header", "X-Env:staging", "X-Env:staging"),
        ("header", "NoColon", "***"),
    ],
)
def test_declared_secret_forms_record_their_literal_shape(
    temp_workspace: TempWorkspace, policy: SecretPolicy, value: str, expected: str
) -> None:
    crawl = create_any_crawl(
        temp_workspace,
        command_argv=["linx", "crawl", "--value", value, f"--value={value}"],
        config={"example": {"value": value}},
        secret_names=SecretNames(flags={"--value": policy}, settings={"example.value": policy}),
    )
    row = crawl_row(crawl.path)

    assert json.loads(row["command_argv"]) == [
        "linx",
        "crawl",
        "--value",
        expected,
        f"--value={expected}",
    ]
    assert json.loads(row["config"]) == {"example": {"value": expected}}


@pytest.mark.parametrize(
    ("policy", "value", "expected_first", "expected_repeated"),
    [
        (True, "alice:s3cret", "***", "***"),
        ("whole", "alice:s3cret", "***", "***"),
        ("header", "X-Env: staging", "***", "X-Env: staging"),
        ("url", "http://ann:s3cret@proxy.test", "***", "http://ann:***@proxy.test"),
        (False, "alice:s3cret", "--token", "alice:s3cret"),
    ],
)
def test_a_flag_shaped_value_does_not_hide_the_following_harmless_argument(
    temp_workspace: TempWorkspace,
    policy: SecretPolicy,
    value: str,
    expected_first: str,
    expected_repeated: str,
) -> None:
    crawl = create_any_crawl(
        temp_workspace,
        command_argv=[
            "linx",
            "crawl",
            "--value",
            "--token",
            "harmless",
            "--token",
            "s3cret",
            "--value",
            value,
            f"--value={value}",
        ],
        secret_names=SecretNames(flags={"--value": policy, "--token": "whole"}),
    )

    assert json.loads(crawl_row(crawl.path)["command_argv"]) == [
        "linx",
        "crawl",
        "--value",
        expected_first,
        "harmless",
        "--token",
        "***",
        "--value",
        expected_repeated,
        f"--value={expected_repeated}",
    ]


@pytest.mark.parametrize("policy", [True, "whole", "header", "url"])
def test_unset_secret_forms_remain_unset(
    temp_workspace: TempWorkspace, policy: SecretPolicy
) -> None:
    crawl = create_any_crawl(
        temp_workspace,
        config={"example": {"value": None}},
        secret_names=SecretNames(settings={"example.value": policy}),
    )

    assert json.loads(crawl_row(crawl.path)["config"]) == {"example": {"value": None}}
