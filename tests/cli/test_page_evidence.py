"""Show how HTTP response evidence qualifies a Page's Indexability in the CLI."""

import re

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site, Status
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.workspace import TempWorkspace


def test_evidence_guidance_is_discoverable() -> None:
    result = run_cli("schema", "pages")
    assert result.exit_code == 0, result.stderr
    schema = result.json()
    assert schema["schema_version"] == 1
    (table,) = schema["items"]
    columns = {column["name"]: column for column in table["columns"]}
    for name in ("indexability", "redirect_type"):
        assert columns[name].keys() == {
            "name",
            "description",
            "type",
            "nullable",
            "primary_key",
            "references",
            "format",
            "values",
        }
        assert columns[name]["type"] == "TEXT"

    guidance = columns["indexability"]["description"].casefold()
    assert re.search(r"\bindexable\b[^.]*\bno (?:observed |recorded )?exclusion\b", guidance)
    for status in (204, 205):
        assert re.search(
            rf"\b{status}\b(?:[^.\d]*\b20[45]\b)?[^.\d]*\b(?:no|without) (?:content|body)\b",
            guidance,
        )
    assert re.search(
        r"\b206\b[^.\d]*\b(?:partial|fragment|incomplete|"
        r"(?:not|never|cannot)[^.\d]*\b(?:complete|full) (?:document|page))\b",
        guidance,
    )
    assert re.search(r"\b304\b[^.\d]*\b(?:no|without) (?:response )?body\b", guidance)

    redirects = columns["redirect_type"]["description"].casefold()
    assert re.search(r"http[ _-]redirect", redirects)
    assert re.search(
        r"\b(?:except|excludes?|excluding|other than|but not) (?:http )?304\b|"
        r"\b304\b[^.]*\b(?:not|never) (?:an? )?(?:http[ _-])?redirect\b",
        redirects,
    )


def test_range_is_visible_on_the_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    partial = Status(
        206,
        content_type="text/html",
        body="<html><head><!--ABCDEFGHIJK",
        headers=[("Content-Range", "bytes 0-26/1362")],
    )
    site = fixture_site(Site({"/part": partial}))
    url = site.url("/part")
    crawl = crawl_result(url, retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"

    result = run_cli("page", url, "--headers")
    assert result.exit_code == 0, result.stderr
    page = result.json()
    assert page["columns"]["status_code"] == 206
    assert page["columns"]["indexability"] == "indexable"
    assert {"name": "Content-Range", "value": "bytes 0-26/1362"} in page["headers"]
