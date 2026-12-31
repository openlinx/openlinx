"""Verify that List input supplies all Seeds to one foreground Crawl."""

from pathlib import Path

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row, query
from tests.support.network import closed_port
from tests.support.workspace import TempWorkspace


def test_two_seeds_from_standard_input_complete_in_one_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/a": Page(body="<title>A</title>", after="/b"),
                "/b": Page(body="<title>B</title>", after="/a"),
            }
        )
    )
    a, b = server.url("/a"), server.url("/b")

    result = run_cli("crawl", "--list", "-", input=f"{b}#top\n{a}\n")

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert (data["state"], data["crawl_mode"], data["seed"], data["seed_count"]) == (
        "completed",
        "list",
        f"{b}#top",
        2,
    )
    file = Path(data["crawl_file"])
    assert crawl_row(file)["crawl_mode"] == "list"
    assert query(file, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, f"{b}#top"),
        (2, a),
    ]
    assert query(
        file,
        "SELECT url, crawl_depth, discovered_via, found_on_url_id, fetch_state "
        "FROM urls ORDER BY url",
    ) == [(a, 0, "list", None, "fetched"), (b, 0, "list", None, "fetched")]
    assert sorted(request.path for request in server.requests) == ["/a", "/b", "/robots.txt"]


def test_one_unreachable_origin_does_not_decide_the_whole_list(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/good": Page(body="OK")}))
    bad = f"http://127.0.0.1:{closed_port()}/bad"
    good = site.url("/good")

    result = run_cli(
        "crawl",
        "--list",
        "-",
        "--network-wait",
        "0",
        "--retries",
        "0",
        "--concurrency",
        "1",
        input=f"{bad}\n{good}\n",
    )

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert data["state"] == "completed"
    assert query(
        Path(data["crawl_file"]), "SELECT url, fetch_state, status_code FROM urls ORDER BY id"
    ) == [(bad, "error", None), (good, "fetched", 200)]
    assert [request.path for request in site.requests] == ["/robots.txt", "/good"]


def test_two_crawl_modes_at_once_are_rejected(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "http://site.test/", "--list", "missing.txt")

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["mode_conflict"]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


def test_detach_is_rejected_before_opening_a_list(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "--list", "missing.txt", "--detach")

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["option_conflict"]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


def test_a_second_list_cannot_replace_the_first(temp_workspace: TempWorkspace) -> None:
    result = run_cli("crawl", "--list", "one.txt", "--list=two.txt")

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["option_conflict"]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


def test_a_file_named_like_the_list_option_is_a_value(temp_workspace: TempWorkspace) -> None:
    (temp_workspace.root / "--list").write_text("# no URLs yet")

    result = run_cli("--", "crawl", "--list", "--list")

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["empty_list"]


def test_a_list_without_urls_is_rejected(temp_workspace: TempWorkspace) -> None:
    path = temp_workspace.root / "urls.txt"
    path.write_text("# nothing yet\n")

    result = run_cli("crawl", "--list", str(path))

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["empty_list"]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


def test_an_entirely_invalid_list_reports_the_count_before_empty_list(
    temp_workspace: TempWorkspace,
) -> None:
    result = run_cli("crawl", "--list", "-", input="ftp://site.test/a\n/b\n# ignored\n")

    assert result.exit_code == 2, result.stderr
    assert [line["code"] for line in result.stderr_json_lines()] == [
        "list_invalid_lines",
        "empty_list",
    ]
    assert result.stderr_json_lines()[0]["details"] == {"count": 2}
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


def test_a_subfolder_scope_needs_follow_links_mode(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/shop/a": Page(body="A")}))
    path = temp_workspace.root / "urls.txt"
    path.write_text(site.url("/shop/a"))

    result = run_cli("crawl", "--list", str(path), "--scope", "subfolder")

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["option_conflict"]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []
    assert site.requests == ()


def test_listed_seeds_keep_their_order(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body="A"), "/b": Page(body="B")}))
    a, b = site.url("/a"), site.url("/b")
    path = temp_workspace.root / "urls.txt"
    path.write_text(f"  {b}#top  \n{a}\n{b}\n", encoding="utf-8")

    result = run_cli("crawl", "--list", str(path))

    assert result.exit_code == 0, result.stderr
    file = Path(result.json()["crawl_file"])
    assert query(file, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, f"{b}#top"),
        (2, a),
    ]
    assert sorted(request.path for request in site.requests) == ["/a", "/b", "/robots.txt"]


def test_stripping_parameters_keeps_the_first_spelling_and_counts_only_invalid_lines(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))
    a = site.url("/a")
    first = f"{a}?hl=fr#top"

    result = run_cli(
        "crawl",
        "--list",
        "-",
        "--strip-params",
        "hl",
        input=f"/relative\n{first}\n{a}?hl=en\nftp://site.test/\n{a}\n",
    )

    assert result.exit_code == 0, result.stderr
    data = result.json()
    assert [(w["code"], w["details"]) for w in data["warnings"]] == [
        ("list_invalid_lines", {"count": 2})
    ]
    assert (data["seed"], data["seed_count"]) == (first, 1)
    file = Path(data["crawl_file"])
    assert query(file, "SELECT position, url FROM seeds") == [(1, first)]
    assert query(file, "SELECT url FROM urls") == [(a,)]
    assert [request.path for request in site.requests] == ["/robots.txt", "/a"]
