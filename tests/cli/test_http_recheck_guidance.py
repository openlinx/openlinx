"""Check the first action and general remedy of each HTTP recheck Rule."""

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_four_conditional_instructions(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    cases = {
        "internal-4xx": (
            ("429", "reduce the request rate", "verify the target"),
            ("301", "410"),
        ),
        "internal-5xx": (
            ("503", "service availability", "maintenance", "server logs"),
            ("server error",),
        ),
        "image-broken": (
            ("429", "503", "verify the target", "image content"),
            ("restore the image",),
        ),
        "canonical-to-non-indexable": (
            ("429", "503", "verify the canonical target"),
            ("preferred, Indexable URL",),
        ),
    }
    default = run_cli("rules")
    listed = run_cli("rules", "list")
    assert (default.exit_code, listed.exit_code) == (0, 0)
    assert listed.json() == default.json()
    items = {rule["id"]: rule["how_to_fix"] for rule in listed.json()["items"]}
    for rule_id, (checks, remedies) in cases.items():
        shown = run_cli("rules", "show", rule_id)
        assert shown.exit_code == 0, shown.stderr
        text = items[rule_id]
        assert shown.json()["how_to_fix"] == text
        first = text.split(". ", 1)[0]
        for check in checks:
            assert check in first, text
        if rule_id == "internal-5xx":
            assert "503 alone does not establish rate limiting" in text
        before, command, after = text.partition("linx http-rechecks")
        assert command
        assert "Internal URLs" in before
        assert "Retry-After" in after
        assert "load limits" in after
        assert "investigate persistent failures" in after.lower()
        for remedy in remedies:
            assert remedy.lower() in after.lower(), text

    site = fixture_site(Site({"/": Page(body="OK")}))
    fresh = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert fresh.summary.state == "completed"
    saved = dict(query(fresh.crawl_file, "SELECT id, how_to_fix FROM rules"))
    for rule_id in cases:
        assert saved[rule_id] == items[rule_id]
