"""Keep CLI fixtures available when pytest selects files across packages."""

import subprocess

from tests.support.cli import CLI_PROCESS_TIMEOUT, REPO_ROOT
from tests.support.processes import python_command


def test_cli_fixtures_are_visible_after_selecting_a_parent_package_file() -> None:
    command = python_command(
        "-m",
        "pytest",
        "--setup-plan",
        "--no-cov",
        "-p",
        "no:cacheprovider",
        "-q",
        "tests/cli/test_help.py",
        "tests/test_naming.py",
        "tests/cli/test_doctor_skill.py::test_current_project_codex_skill",
        "tests/cli/test_store_setting.py::test_the_store_setting_in_the_template",
    )
    plan = subprocess.run(
        command.argv,
        cwd=REPO_ROOT,
        env=command.env,
        capture_output=True,
        timeout=CLI_PROCESS_TIMEOUT,
        check=False,
    )

    assert plan.returncode == 0, (plan.stdout, plan.stderr)
