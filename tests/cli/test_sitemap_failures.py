"""Check failed sitemap redirect chains without dropping their successful siblings."""

from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Site, Sitemap
from tests.support.cli import run_cli
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize("chain", [["/loop"], ["/loop", "/bridge"]])
def test_a_looping_file_reports_one_failure_and_its_sibling_is_read(
    temp_workspace: TempWorkspace, fixture_site: StartSite, chain: list[str]
) -> None:
    site = fixture_site(
        Site(
            {
                "/loop": Redirect(chain[-1]),
                "/bridge": Redirect("/loop"),
                "/good": Sitemap(["/ok"]),
                "/ok": Page(body="OK"),
            }
        )
    )

    done = run_cli("crawl", "--sitemap", site.url("/loop"), "--sitemap", site.url("/good"))

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert result["state"] == "completed"
    file = Path(result["crawl_file"])
    assert query(file, "SELECT url FROM urls WHERE in_redirect_loop = 1 ORDER BY id") == [
        (site.url(path),) for path in chain
    ]
    assert query(file, "SELECT address FROM pages") == [(site.url("/ok"),)]
    assert [r.path for r in site.requests] == ["/robots.txt", "/loop", "/good", *chain[1:], "/ok"]
    assert [(w["code"], w["details"]) for w in result["warnings"]] == [
        ("sitemap_failed", {"url": site.url(chain[-1]), "reason": "redirect_loop"})
    ]


def test_a_redirect_limit_prevents_reading_a_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/start": Redirect("/map"), "/map": Sitemap(["/never"])}))

    done = run_cli("crawl", "--sitemap", site.url("/start"), "--max-redirects", "0")

    assert done.exit_code == 0, done.stderr
    result = done.json()
    assert (result["state"], result["seed_count"]) == ("completed", 0)
    assert [r.path for r in site.requests] == ["/robots.txt", "/start"]
    assert query(
        Path(result["crawl_file"]), "SELECT url, skip_reason FROM urls WHERE fetch_state='skipped'"
    ) == [(site.url("/map"), "max_redirects")]
    assert [(w["code"], w["details"]) for w in result["warnings"]] == [
        ("sitemap_failed", {"url": site.url("/start"), "reason": "max_redirects"})
    ]
