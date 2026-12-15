"""Check how Doctor summarises ordered measurements and explains failures."""

from openlinx.diagnostics.check import Check
from openlinx.output.diagnostics import Outcome
from openlinx.services.doctor import report_outcome


def test_failed_report_retains_every_check_and_names_only_the_failures() -> None:
    checks = (
        Check(id="python", status="fail", message="Unsupported Python.", hint=None, details={}),
        Check(id="tls", status="warn", message="TLS skipped.", hint=None, details={}),
        Check(id="workspace", status="ok", message="Workspace available.", hint=None, details={}),
        Check(id="network", status="fail", message="Cannot connect.", hint=None, details={}),
    )

    result = report_outcome(checks)

    assert isinstance(result, Outcome)
    assert result.result["status"] == "fail"
    assert result.result["counts"] == {"ok": 1, "warn": 1, "fail": 2}
    assert [check["id"] for check in result.result["checks"]] == [
        "python",
        "tls",
        "workspace",
        "network",
    ]
    diagnostic = result.error.diagnostic
    assert (result.error.exit_code, diagnostic.level, diagnostic.code) == (
        1,
        "error",
        "doctor_checks_failed",
    )
    assert all(check in diagnostic.message for check in ("python", "network"))
    assert all(check not in diagnostic.message for check in ("tls", "workspace"))


def test_warning_report_is_an_ordinary_result() -> None:
    checks = (
        Check(id="python", status="ok", message="Python is supported.", hint=None, details={}),
        Check(id="tls", status="warn", message="TLS skipped.", hint=None, details={}),
    )

    result = report_outcome(checks)

    assert isinstance(result, dict)
    assert result["status"] == "warn"
    assert result["counts"] == {"ok": 1, "warn": 1, "fail": 0}
