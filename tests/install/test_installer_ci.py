"""Check the POSIX installer's privilege boundary and its dedicated CI job."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_no_elevation_in_the_scripts() -> None:
    script = (ROOT / "scripts/install.sh").read_text(encoding="utf-8").lower()
    assert "sudo" not in script
    assert "runas" not in script


@pytest.fixture
def posix_job() -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(
        (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )
    assert "install-posix" in workflow["jobs"]
    job: dict[str, Any] = workflow["jobs"]["install-posix"]
    return job


@pytest.fixture
def install_step(posix_job: dict[str, Any]) -> dict[str, Any]:
    steps: list[dict[str, Any]] = posix_job["steps"]
    (step,) = (step for step in steps if "OPENLINX_TEST_WHEELHOUSE" in step.get("env", {}))
    return step


def test_posix_install_job_checks_the_script_and_runs_the_install_tests(
    posix_job: dict[str, Any], install_step: dict[str, Any]
) -> None:
    assert posix_job["runs-on"] == "${{ matrix.os }}"
    assert posix_job["strategy"]["matrix"] == {"os": ["ubuntu-latest", "macos-latest"]}
    assert "if" not in posix_job
    assert not posix_job.get("continue-on-error")
    assert posix_job["defaults"]["run"]["shell"] == "bash"

    steps = posix_job["steps"]
    shellcheck = "shellcheck -s sh scripts/install.sh"
    for step in steps:
        label = step.get("name", step.get("uses"))
        assert not step.get("continue-on-error"), label
        if step.get("run") == shellcheck:
            assert step.get("if") == "runner.os == 'Linux'", label
        else:
            assert "if" not in step, label

    [setup_uv] = [step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert setup_uv["with"]["python-version"] == "3.14"
    assert setup_uv["with"]["version"] == "0.13.4"

    commands = {step["run"].strip(): step for step in steps if "run" in step}
    assert shellcheck in commands
    assert (
        "bash scripts/prepare_installer_wheels.sh\n"
        'uv pip install --target "$RUNNER_TEMP/old" --only-binary=:all: --no-deps uv==0.8.0'
    ) in commands
    report = '"$RUNNER_TEMP/pytest-install-posix.xml"'
    run = install_step["run"].splitlines()
    assert run[0] in (
        f"uv run pytest tests/install --no-cov --junitxml={report}",
        f"uv run pytest tests/install --junitxml={report} --no-cov",
    )
    assert run[1] == f"uv run python - {report} <<'PY'"
    assert run[-1] == "PY"
    env = install_step["env"]
    assert env["OPENLINX_TEST_UV_OLD"] == "${{ runner.temp }}/old/bin/uv"
    assert env["OPENLINX_TEST_WHEELHOUSE"] == "${{ runner.temp }}/wheels"
    assert env["OPENLINX_TEST_LIVE_DOCTOR"] == "${{ runner.os == 'macOS' && '1' || '0' }}"
    assert env["OPENLINX_TEST_UV_BOOTSTRAP"] == "1"


def test_posix_ci_enables_root_warning_only_on_linux(install_step: dict[str, Any]) -> None:
    assert install_step["env"].get("OPENLINX_TEST_ROOT_WARNING") == (
        "${{ runner.os == 'Linux' && '1' || '0' }}"
    )


_REQUIRED_INSTALLS = {
    "test_successful_install": "test_sh_install",
    "test_step_lines": "test_sh_install",
    "test_uv_installed_into_the_home_folder": "test_sh_bootstrap",
    "test_bootstrap_respects_the_path_option": "test_sh_bootstrap",
    "test_older_cli_rejects_the_skill_flag_in_sh": "test_sh_skill",
    "test_root_warning": "test_sh",
}


@pytest.mark.slow
@pytest.mark.parametrize("required", list(_REQUIRED_INSTALLS))
@pytest.mark.parametrize(
    ("outcome", "exit_code"),
    [("", 0), ("<skipped/>", 1), (None, 1)],
    ids=["passed", "skipped", "missing"],
)
def test_posix_ci_requires_a_successful_install_result(
    install_step: dict[str, Any], tmp_path: Path, required: str, outcome: str | None, exit_code: int
) -> None:
    report = tmp_path / "pytest-install-posix.xml"
    cases = "".join(
        f'<testcase classname="tests.install.{module}" name="{name}">'
        f"{outcome if name == required else ''}</testcase>"
        for name, module in _REQUIRED_INSTALLS.items()
        if name != required or outcome is not None
    )
    report.write_text(
        '<testsuites><testsuite><testcase name="test_windows_install"><skipped/></testcase>'
        f"{cases}</testsuite></testsuites>",
        encoding="utf-8",
    )
    checker = "\n".join(install_step["run"].splitlines()[2:-1])
    for runner_os in ("Linux", "macOS"):
        result = subprocess.run(
            [sys.executable, "-", str(report)],
            env={
                **os.environ,
                "RUNNER_OS": runner_os,
                "OPENLINX_TEST_ROOT_WARNING": "1" if runner_os == "Linux" else "0",
            },
            input=checker,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if required == "test_root_warning" and runner_os == "macOS":
            assert result.returncode == 0, (runner_os, result.stderr)
        else:
            assert result.returncode == exit_code, (runner_os, result.stderr)
