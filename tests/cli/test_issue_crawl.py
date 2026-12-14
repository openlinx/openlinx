"""Read Issues through the public Command after crawling a synthetic site."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Robots, Site, Status
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_issues_of_a_fixture_crawl_on_every_os(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    workspace = temp_workspace.root / "fixture workspace"
    workspace_options = ("--workspace", str(workspace))
    initialized = run_cli("init", *workspace_options)
    assert initialized.exit_code == 0, initialized.stderr

    site = fixture_site(
        Site(
            routes={
                "/robots.txt": Robots("User-agent: *\nAllow: /\n"),
                "/e2e/": Page(
                    body="<title>Home</title><h1>Home</h1><h2>Links</h2>"
                    '<a href="/e2e/notitle">Article</a><a href="/e2e/gone">Gone</a>'
                ),
                "/e2e/notitle": Page(body="<h1>Article</h1><h2>Section</h2>"),
                "/e2e/gone": Status(404),
            }
        )
    )
    seed = site.url("/e2e/")
    missing_title = site.url("/e2e/notitle")
    gone = site.url("/e2e/gone")

    crawl = run_cli_process("crawl", seed, *workspace_options, timeout=CRAWL_PROCESS_TIMEOUT)
    assert crawl.exit_code == 0, crawl.stderr
    result = crawl.json()
    assert (result["state"], result["pages"]) == ("completed", 2)
    assert result["urls"] == {"discovered": 3, "fetched": 3, "errors": 0, "skipped": 0, "queued": 0}
    assert result["status_classes"] == {"2xx": 2, "3xx": 0, "4xx": 1, "5xx": 0, "other": 0}
    crawl_file = Path(result["crawl_file"])
    assert crawl_file.resolve().is_relative_to(workspace.resolve())
    assert query(crawl_file, "SELECT url, status_code FROM urls ORDER BY url") == [
        (seed, 200),
        (gone, 404),
        (missing_title, 200),
    ]
    assert query(
        crawl_file, "SELECT address, title_1, title_count FROM pages ORDER BY address"
    ) == [
        (seed, "Home", 1),
        (missing_title, None, 0),
    ]

    listed = run_cli_process("issues", *workspace_options)
    assert listed.exit_code == 0, listed.stderr
    assert [
        (item["rule_id"], item["affected_count"])
        for item in listed.json()["items"]
        if item["rule_id"] in {"internal-4xx", "title-missing"}
    ] == [("internal-4xx", 1), ("title-missing", 1)]

    selection = (*workspace_options, "--crawl", str(crawl_file))
    affected = run_cli_process("issues", "internal-4xx", *selection)
    assert affected.exit_code == 0, affected.stderr
    detail = affected.json()
    assert (detail["rule"]["rule_id"], detail["total"], detail["items"], detail["next_cursor"]) == (
        "internal-4xx",
        1,
        [{"url": gone, "detail": {"status_code": 404}}],
        None,
    )

    title = run_cli_process("issues", "title-missing", *selection, "--format", "jsonl")
    assert title.exit_code == 0, title.stderr
    assert [json.loads(line) for line in title.stdout.splitlines()] == [
        {"url": missing_title, "detail": None}
    ]

    assert sorted((request.method, request.path) for request in site.requests) == [
        ("GET", "/e2e/"),
        ("GET", "/e2e/gone"),
        ("GET", "/e2e/notitle"),
        ("GET", "/robots.txt"),
    ]


def test_issues_cursor_distinguishes_membership_from_inlink_key_changes(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    workspace = ("--workspace", str(temp_workspace.root))
    initialized = run_cli("init", *workspace)
    assert initialized.exit_code == 0, initialized.stderr
    site = fixture_site(
        Site(
            routes={
                "/": Page(
                    body='<h1>Home</h1><a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>'
                ),
                "/a": Page(body='<p>A</p><a href="/b">B</a>'),
                "/b": Page(body="<p>B</p>"),
                "/c": Page(body="<p>C</p>"),
            }
        )
    )
    crawled = run_cli_process("crawl", site.url("/"), *workspace, timeout=CRAWL_PROCESS_TIMEOUT)
    assert crawled.exit_code == 0, crawled.stderr
    crawl = crawled.json()
    assert (crawl["state"], crawl["pages"]) == ("completed", 4)
    path = Path(crawl["crawl_file"])

    args = ("issues", "h1-missing", "--crawl", str(path), "--limit", "1")
    first = run_cli_process(*args, "--fields", "url,unique_inlinks")
    assert first.exit_code == 0, first.stderr
    page = first.json()
    assert (page["total"], page["items"]) == (3, [{"url": site.url("/b"), "unique_inlinks": 2}])
    cursor = page["next_cursor"]
    assert isinstance(cursor, str)
    assert cursor

    with closing(sqlite3.connect(path)) as connection, connection:
        deleted = connection.execute(
            "DELETE FROM affected_urls WHERE rule_id = 'h1-missing' AND url_id = "
            "(SELECT id FROM urls WHERE url = ?)",
            (site.url("/b"),),
        )
        assert deleted.rowcount == 1

    continued = run_cli_process(*args, "--cursor", cursor, "--fields", "url,unique_inlinks")
    assert continued.exit_code == 0, continued.stderr
    following = continued.json()
    assert (following["total"], following["items"]) == (
        2,
        [{"url": site.url("/a"), "unique_inlinks": 1}],
    )

    with closing(sqlite3.connect(path)) as connection, connection:
        updated = connection.execute(
            "UPDATE pages SET unique_inlinks = 3 WHERE address = ?", (site.url("/a"),)
        )
        assert updated.rowcount == 1

    invalidated = run_cli_process(*args, "--cursor", cursor)
    assert (invalidated.exit_code, invalidated.stdout) == (2, b"")
    (error,) = invalidated.errors()
    assert error["code"] == "invalid_cursor"


def test_description_pixel_limit_in_a_new_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # Fullwidth characters occupy one em at the 14 px description font size.
    below = "日" * 70
    above = "日" * 71
    site = fixture_site(
        Site(
            routes={
                "/width/": Page(
                    body=f'<meta name="description" content="{below}"><a href="wide">Wide</a>'
                ),
                "/width/wide": Page(body=f'<meta name="description" content="{above}">'),
            }
        )
    )
    options = ("--workspace", str(temp_workspace.root))
    assert run_cli("init", *options).exit_code == 0
    crawl = run_cli("crawl", site.url("/width/"), *options)
    assert crawl.exit_code == 0, crawl.stderr
    result = crawl.json()
    assert (result["state"], result["pages"]) == ("completed", 2)

    detail = run_cli("issues", "meta-description-too-long", *options)
    assert detail.exit_code == 0, detail.stderr
    issue = detail.json()
    assert issue["total"] == 1
    assert issue["items"] == [
        {"url": site.url("/width/wide"), "detail": {"length": 71, "width_px": 994}},
    ]
    assert query(
        Path(result["crawl_file"]),
        "SELECT meta_description_1_length, meta_description_1_width_px FROM pages ORDER BY address",
    ) == [(70, 980), (71, 994)]
