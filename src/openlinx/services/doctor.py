"""Run Doctor checks and combine measured results into a report."""

import platform
import sys
from collections.abc import Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any

from openlinx import __version__
from openlinx.crawl.settings import CrawlSettings
from openlinx.crawl.urls import InvalidUrl, normalize_url
from openlinx.diagnostics.check import Check, CheckStatus
from openlinx.diagnostics.network import network_checks
from openlinx.diagnostics.package import installed_package_check
from openlinx.diagnostics.path import installed_command_check
from openlinx.diagnostics.python_version import python_check
from openlinx.diagnostics.skill import skill_checks
from openlinx.diagnostics.wal import wal_check
from openlinx.diagnostics.workspace import inspect_workspace
from openlinx.output.codes import DOCTOR_CHECKS_FAILED, USAGE_ERROR
from openlinx.output.diagnostics import OpenLinxError, Outcome
from openlinx.store.settings import StoreSettings
from openlinx.workspace.tables import SettingsTables


def report_outcome(checks: Sequence[Check]) -> dict[str, Any] | Outcome:
    """Preserve the full report when failed checks also need an error on stderr."""
    counts: dict[CheckStatus, int] = {"ok": 0, "warn": 0, "fail": 0}
    for check in checks:
        counts[check.status] += 1
    status: CheckStatus = "fail" if counts["fail"] else "warn" if counts["warn"] else "ok"
    # Doctor must be able to produce the report when msgspec cannot be imported.
    document = {
        "status": status,
        "version": __version__,
        "counts": counts,
        "checks": tuple(
            {
                "id": check.id,
                "status": check.status,
                "message": check.message,
                "hint": check.hint,
                "details": deepcopy(check.details),
            }
            for check in checks
        ),
    }
    if status == "fail":
        failed_ids = ", ".join(check.id for check in checks if check.status == "fail")
        return Outcome(
            document, OpenLinxError(DOCTOR_CHECKS_FAILED, f"Failed checks: {failed_ids}.")
        )
    return document


def run_doctor(
    url: str, *, cwd: Path, home: Path, workspace: Path | None, tables: SettingsTables
) -> dict[str, Any] | Outcome:
    """Measure the checks available to Doctor."""
    normalized = normalize_url(url)
    if isinstance(normalized, InvalidUrl):
        raise OpenLinxError(USAGE_ERROR, "--url must be a valid HTTP or HTTPS URL.")
    running_python = python_check(
        sys.version_info[:3], version=platform.python_version(), executable=sys.executable
    )
    inspection = inspect_workspace(cwd=cwd, home=home, flag=workspace, tables=tables)
    settings = inspection.settings
    data_dir = None if inspection.workspace is None else inspection.workspace.data_dir
    setting = None if settings is None else settings.table(StoreSettings)
    crawl_settings = None if settings is None else settings.table(CrawlSettings)
    network, tls = network_checks(url, normalized, crawl_settings)
    return report_outcome(
        (
            running_python,
            installed_package_check(),
            installed_command_check(),
            inspection.check,
            wal_check(None if setting is None else setting.journal_mode, data_dir),
            network,
            tls,
            *skill_checks(home, cwd),
        )
    )
