"""Check whole-document Rules on Pages with matching full and partial responses."""

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.query import QueryRequest, issue_detail, pages
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.crawling import crawl_result
from tests.support.workspace import TempWorkspace

_LONG_AND_MULTIPLE = (
    "title-too-long",
    "title-same-as-h1",
    "title-multiple",
    "meta-description-too-long",
    "meta-description-multiple",
    "h1-too-long",
    "h1-multiple",
)
_SHORT = ("title-too-short", "meta-description-too-short")
_DUPLICATES = ("title-duplicate", "meta-description-duplicate", "h1-duplicate", "exact-duplicate")


@pytest.mark.parametrize(
    ("html", "values", "expected"),
    [
        pytest.param(
            f"<title>{'A' * 71}</title><title>Other</title>"
            f'<meta name="description" content="{"A" * 156}">'
            '<meta name="description" content="Other">'
            f"<h1>{'A' * 71}</h1><h1>Other</h1>",
            {
                "title_1": "A" * 71,
                "title_1_length": 71,
                "title_count": 2,
                "meta_description_1": "A" * 156,
                "meta_description_1_length": 156,
                "meta_description_count": 2,
                "h1_1": "A" * 71,
                "h1_1_length": 71,
                "h1_count": 2,
            },
            _LONG_AND_MULTIPLE,
            id="long-and-multiple",
        ),
        pytest.param(
            '<title>Blue</title><meta name="description" content="Shoes">',
            {
                "title_1": "Blue",
                "title_1_length": 4,
                "title_count": 1,
                "meta_description_1": "Shoes",
                "meta_description_1_length": 5,
                "meta_description_count": 1,
            },
            _SHORT,
            id="short",
        ),
    ],
)
def test_a_fragment_cannot_trigger_length_or_multiplicity_advice(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    html: str,
    values: dict[str, str | int],
    expected: tuple[str, ...],
) -> None:
    body = html + '<a href="/part">Product</a>'
    site = fixture_site(Site({"/full": Page(body=body), "/part": Status(206, body=body)}))
    crawl = crawl_result(site.url("/full"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)

    fields = ",".join(("url_path", "status_code", "indexability", "content_hash", *values))
    full, part = pages(request, fields=fields).items
    content_hash = full["content_hash"]
    assert isinstance(content_hash, str)
    assert content_hash
    shared = {"indexability": "indexable", "content_hash": content_hash, **values}
    assert full == {"url_path": "/full", "status_code": 200, **shared}
    assert part == {"url_path": "/part", "status_code": 206, **shared}

    rules = (*_LONG_AND_MULTIPLE, *_SHORT)
    actual = {rule: issue_detail(request, rule, fields="url").items for rule in rules}
    assert actual == {
        rule: [{"url": site.url("/full")}] if rule in expected else [] for rule in rules
    }


def _duplicate_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, *, second_full: bool
) -> QueryRequest:
    body = (
        '<title>Shoes</title><meta name="description" content="Blue shoes">'
        '<h1>Shoes</h1><a href="/part">Product</a>'
    )
    if second_full:
        body += '<a href="/two">Other product</a>'
    full = Page(body=body)
    site = fixture_site(Site({"/one": full, "/two": full, "/part": Status(206, body=body)}))
    crawl = crawl_result(site.url("/one"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)

    fields = "url_path,status_code,indexability,title_1,meta_description_1,h1_1,content_hash"
    measured = pages(request, fields=fields).items
    content_hash = measured[0]["content_hash"]
    assert isinstance(content_hash, str)
    assert content_hash
    shared = {
        "indexability": "indexable",
        "title_1": "Shoes",
        "meta_description_1": "Blue shoes",
        "h1_1": "Shoes",
        "content_hash": content_hash,
    }
    expected = [
        {"url_path": "/one", "status_code": 200, **shared},
        {"url_path": "/part", "status_code": 206, **shared},
    ]
    if second_full:
        expected.append({"url_path": "/two", "status_code": 200, **shared})
    assert measured == expected
    return request


def test_a_fragment_cannot_create_a_duplicate(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = _duplicate_crawl(temp_workspace, fixture_site, second_full=False)

    actual = {rule: issue_detail(request, rule, fields="url").items for rule in _DUPLICATES}
    assert actual == {rule: [] for rule in _DUPLICATES}


def test_a_fragment_cannot_join_a_duplicate_group(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = _duplicate_crawl(temp_workspace, fixture_site, second_full=True)

    actual = {}
    for rule in _DUPLICATES:
        rows = issue_detail(request, rule, fields="url_path,detail").items
        actual[rule] = sorted((row["url_path"], row["detail"]["pages"]) for row in rows)
    assert actual == {rule: [("/one", 2), ("/two", 2)] for rule in _DUPLICATES}
