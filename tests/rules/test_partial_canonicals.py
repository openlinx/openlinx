"""Check which canonical observations survive when a Page is only a partial response."""

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site, Status
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_a_partial_source_retains_the_declaration_without_advice(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/decl": Status(206, body='<head><link rel="canonical" href="/busy"></head>'),
                "/busy": Status(429, headers=[("Retry-After", "0")]),
            }
        )
    )
    source, target = site.url("/decl"), site.url("/busy")
    crawl = crawl_result(source, retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert [(r.method, r.path) for r in site.requests if r.path == "/busy"] == [("GET", "/busy")]
    file = crawl.crawl_file
    assert query(
        file,
        """SELECT pages.status_code, urls.parsed, canonical_count, canonical_relative,
                  canonical_url, indexability_status
           FROM pages JOIN urls ON urls.id = pages.url_id WHERE urls.url = ?""",
        (source,),
    ) == [(206, 1, 1, 1, target, "canonicalised")]
    assert query(
        file,
        """SELECT links.type, target.url, target.status_code
           FROM links JOIN urls AS target ON target.id = links.target_url_id""",
    ) == [("canonical", target, 429)]
    assert (
        query(
            file,
            """SELECT rule_id FROM affected_urls
           WHERE rule_id IN ('canonicalised', 'canonical-relative', 'canonical-to-non-indexable')
           ORDER BY rule_id""",
        )
        == []
    )

    selection = ("--crawl", str(file))
    targets = run_cli(
        "http-rechecks", *selection, "--fields", "url,source_count,canonical_issue_count"
    )
    assert targets.exit_code == 0, targets.stderr
    assert targets.json()["items"] == [
        {"url": target, "source_count": 1, "canonical_issue_count": 0}
    ]
    sources = run_cli(
        "http-rechecks", target, *selection, "--fields", "source_url,role,rule_id,target_reason"
    )
    assert sources.exit_code == 0, sources.stderr
    assert sources.json()["items"] == [
        {"source_url": source, "role": "canonical", "rule_id": None, "target_reason": None}
    ]


def test_a_partial_source_can_contain_conflicting_declarations(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    head = '<head><link rel="canonical" href="/red"><link rel="canonical" href="/blue"></head>'
    site = fixture_site(
        Site(
            {
                "/full": Status(200, body=head + '<a href="/part">Part</a>'),
                "/part": Status(206, body=head),
                "/red": Status(200, content_type="text/plain"),
                "/blue": Status(200, content_type="text/plain"),
            }
        )
    )
    crawl = crawl_result(site.url("/full"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert query(
        crawl.crawl_file,
        """SELECT url_path, status_code, canonical_count, canonical_url
           FROM pages ORDER BY url_path""",
    ) == [("/full", 200, 2, None), ("/part", 206, 2, None)]
    assert query(
        crawl.crawl_file,
        """SELECT url FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id = 'canonical-conflicting' ORDER BY url""",
    ) == [(site.url("/full"),)]
