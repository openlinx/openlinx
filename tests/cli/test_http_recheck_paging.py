"""Verify paging and cursor selection for both forms of the HTTP rechecks Command."""

from shutil import copyfile

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.workspace import TempWorkspace


def test_change_projection_between_target_batches(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    busy = Status(429, headers=[("Retry-After", "0")])
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/c">C</a><a href="/b">B</a><a href="/a">A</a>'),
                "/a": busy,
                "/b": Status(503),
                "/c": busy,
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    selected = ("http-rechecks", "--crawl", str(crawl.crawl_file))

    first = run_cli(*selected, "--limit", "1", "--fields", "url")
    assert first.exit_code == 0, first.stderr
    batch = first.json()
    assert (batch["total"], batch["items"]) == (3, [{"url": site.url("/a")}])
    cursor = batch["next_cursor"]
    assert isinstance(cursor, str)
    assert cursor

    last = run_cli(
        *selected,
        "--cursor",
        cursor,
        "--limit",
        "2",
        "--fields",
        "status_code",
        "--format",
        "jsonl",
    )
    assert last.exit_code == 0, last.stderr
    assert last.stdout == b'{"status_code":503}\n{"status_code":429}\n'


def test_a_recheck_cursor_cannot_switch_files(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/a">A</a><a href="/b">B</a>'),
                "/a": Status(503),
                "/b": Status(503),
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    other = copyfile(crawl.crawl_file, temp_workspace.root / "copy.sqlite")
    args = ("http-rechecks", "--limit", "1", "--fields", "url", "--crawl")
    first = run_cli(*args, str(crawl.crawl_file))
    assert first.exit_code == 0, first.stderr
    batch = first.json()
    assert (batch["total"], batch["items"]) == (2, [{"url": site.url("/a")}])
    cursor = batch["next_cursor"]
    assert isinstance(cursor, str)
    assert cursor
    copied = run_cli(*args, str(other))
    assert copied.exit_code == 0, copied.stderr
    assert copied.json()["crawl_id"] == batch["crawl_id"] == crawl.crawl_id

    wrong = run_cli(*args, str(other), "--cursor", cursor)

    assert (wrong.exit_code, wrong.stdout) == (2, b"")
    [error] = wrong.errors()
    assert error["code"] == "invalid_cursor"


def test_a_cursor_cannot_change_targets(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    links = '<a href="/a">A</a><a href="/b">B</a>'
    site = fixture_site(
        Site(
            {
                "/": Page(body=links + '<a href="/other">Other</a>'),
                "/other": Page(body=links),
                "/a": Status(503),
                "/b": Status(503),
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    selected = ("http-rechecks", "--crawl", str(crawl.crawl_file), "--limit", "1")
    first = run_cli(*selected, site.url("/a"))
    assert first.exit_code == 0, first.stderr
    batch = first.json()
    assert batch["total"] == 2
    assert [row["source_url"] for row in batch["items"]] == [site.url("/")]
    cursor = batch["next_cursor"]
    assert isinstance(cursor, str)
    assert cursor

    same = run_cli(*selected, site.url("/a"), "--cursor", cursor)
    assert same.exit_code == 0, same.stderr
    assert [row["source_url"] for row in same.json()["items"]] == [site.url("/other")]
    for changed in ((), (site.url("/b"),)):
        wrong = run_cli(*selected, *changed, "--cursor", cursor)
        assert (wrong.exit_code, wrong.stdout) == (2, b"")
        [error] = wrong.errors()
        assert error["code"] == "invalid_cursor"


def test_a_cursor_splits_two_roles_of_one_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    paths = [f"/fan/p{i:02d}" for i in range(51)]
    index = "".join(f'<a href="{path}">Page</a>' for path in reversed(paths))
    source = Page(body='<img src="/busy"><img src="/busy"><a href="/busy">Busy</a>')
    site = fixture_site(
        Site({"/": Page(body=index), "/busy": Status(503), **dict.fromkeys(paths, source)})
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    selected = ("http-rechecks", "--crawl", str(crawl.crawl_file))
    target = site.url("/busy")
    targets = run_cli(*selected, "--fields", "url,status_code,source_count")
    assert targets.exit_code == 0, targets.stderr
    assert targets.json()["items"] == [{"url": target, "status_code": 503, "source_count": 51}]

    args = (*selected, target, "--limit", "99", "--fields", "source_url,role")
    first = run_cli(*args)
    assert first.exit_code == 0, first.stderr
    batch = first.json()
    cursor = batch["next_cursor"]
    assert isinstance(cursor, str)
    assert cursor

    last = run_cli(*args, "--cursor", cursor)
    assert last.exit_code == 0, last.stderr
    tail = last.json()
    assert (batch["total"], tail["total"], tail["next_cursor"]) == (102, 102, None)
    assert (len(batch["items"]), len(tail["items"])) == (99, 3)
    assert batch["items"][-1] == {"source_url": site.url("/fan/p49"), "role": "hyperlink"}
    assert tail["items"][0] == {"source_url": site.url("/fan/p49"), "role": "image"}
    assert batch["items"] + tail["items"] == [
        {"source_url": site.url(path), "role": role}
        for path in paths
        for role in ("hyperlink", "image")
    ]
