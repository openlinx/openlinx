"""Keep undiscovered URLs distinct from URLs skipped after a robots check."""

import ssl

import pytest
import trustme

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from tests.fixture_site.hosts import FixtureResolver
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Robots, Site, Status
from tests.query.diff_support import counts
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

# Start from URLs so a discovered leaf without a Page still fails the fixture check.
_OBSERVATIONS = """
    SELECT u.url, u.status_code, p.meta_robots_noindex, p.x_robots_tag_noindex, hit.rule_id
    FROM urls AS u LEFT JOIN pages AS p ON p.url_id = u.id
    LEFT JOIN affected_urls AS hit ON hit.url_id = u.id AND hit.rule_id = 'noindex'
"""


@pytest.fixture
def two_ports(temp_workspace: TempWorkspace, fixture_site: StartSite) -> CrawlDiffRequest:
    ca = trustme.CA()
    tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ca.issue_cert("s.test").configure_cert(tls)
    links = '<a href="https://s.test:8001/catalog">A</a><a href="https://s.test:8002/catalog">B</a>'
    home = fixture_site(Site({"/": Page(body=links)}))
    catalog = Page(body='<a href="/leaf">Leaf</a>')
    leaf = Page(body='<meta name="robots" content="noindex"><p>Details</p>')
    down = Status(429, headers=[("Retry-After", "0")])
    up = Robots("User-agent: *\nAllow: /\n")
    first = Site({"/robots.txt": Responses((down, up)), "/catalog": catalog, "/leaf": leaf})
    second = Site({"/robots.txt": Responses((up, down)), "/catalog": catalog, "/leaf": leaf})
    resolver = FixtureResolver(
        {
            ("s.test", 80): home,
            ("s.test", 8001): fixture_site(first, tls),
            ("s.test", 8002): fixture_site(second, tls),
        }
    )
    a, b = (
        crawl_result(
            "http://s.test/",
            resolver=resolver,
            trust_anchors=ca.cert_pem.bytes().decode("ascii"),
            retries=0,
            rate=100,
            user_agent="DiffBot/1",
            pages=InProcessExecutor,
        )
        for _ in range(2)
    )
    assert (a.summary.state, b.summary.state) == ("completed", "completed")
    one, two = "https://s.test:8001", "https://s.test:8002"
    origins = """
        SELECT origin, robots_status_code FROM origins WHERE origin IN (?, ?) ORDER BY origin
    """
    assert query(a.crawl_file, origins, (one, two)) == [(one, 429), (two, 200)]
    assert query(b.crawl_file, origins, (one, two)) == [(one, 200), (two, 429)]
    urls = (one + "/leaf", two + "/leaf")
    leaves = _OBSERVATIONS + " WHERE u.url IN (?, ?)"
    assert query(a.crawl_file, leaves, urls) == [(urls[1], 200, 1, 0, "noindex")]
    assert query(b.crawl_file, leaves, urls) == [(urls[0], 200, 1, 0, "noindex")]
    return CrawlDiffRequest(a.crawl_file, b.crawl_file, urls)


def test_the_measured_origin_switches_between_crawls(two_ports: CrawlDiffRequest) -> None:
    result = crawl_diff(two_ports)
    assert tuple(r.url for r in result.rows) == two_ports.urls
    assert [(r.baseline.coverage, r.candidate.coverage) for r in result.rows] == [
        ("absent", "measured"),
        ("measured", "absent"),
    ]
    decisions = [(r.noindex.result, r.noindex.reason) for r in result.rows]
    assert decisions == [("unknown", "coverage"), ("unknown", "coverage")]
    assert counts(result) == (2, 0, 0, 0, 2)
