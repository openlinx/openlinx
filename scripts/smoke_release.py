"""Install one verified wheel and run its console script outside the checkout."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from hashlib import file_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread


class _FixturePage(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        page = b"<!doctype html><title>OpenLinx release smoke</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)


class _FixtureServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        self.connected = Event()
        super().__init__(("127.0.0.1", 0), _FixturePage)

    def verify_request(self, request: object, client_address: tuple[str, int]) -> bool:
        if client_address[0] != "127.0.0.1":
            return False
        self.connected.set()
        return True


def _run(
    command: list[str], cwd: Path, *, timeout: int, env: dict[str, str] | None = None
) -> bytes:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    if result.returncode:
        output = (result.stdout + result.stderr).decode("utf-8", errors="replace").strip()
        raise ValueError(f"{' '.join(command)} exited {result.returncode}: {output}")
    return result.stdout


def _cli_environment(launcher: Path, home: Path) -> dict[str, str]:
    # Use a new profile and make the installed entry point win Doctor's PATH check.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("LINX_", "OPENLINX_", "XDG_", "PYTHON"))
        and not key.upper().endswith("_PROXY")
        and key.upper()
        not in {"__PYVENV_LAUNCHER__", "VIRTUAL_ENV", "CODEX_SANDBOX_NETWORK_DISABLED"}
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home),
        LOCALAPPDATA=str(home),
        NO_PROXY="127.0.0.1",
        PATH=f"{launcher.parent}{os.pathsep}{os.environ.get('PATH', '')}",
    )
    return env


def _verify_doctor(report: object, version: str, workspace: Path, url: str) -> None:
    if not isinstance(report, dict) or report.get("version") != version:
        raise ValueError(f"expected Doctor {version}, got {report!r}")
    items = report.get("checks")
    if not isinstance(items, list) or not items:
        raise ValueError("Doctor did not report its checks")
    checks: dict[str, dict[str, object]] = {}
    counts = {"ok": 0, "warn": 0, "fail": 0}
    for item in items:
        check_id = item.get("id") if isinstance(item, dict) else None
        status = item.get("status") if isinstance(item, dict) else None
        if (
            not isinstance(check_id, str)
            or not check_id
            or check_id in checks
            or not isinstance(status, str)
            or status not in counts
        ):
            raise ValueError(f"Doctor reported invalid or duplicate checks: {item!r}")
        checks[check_id] = item
        counts[status] += 1
    reported = report.get("counts")
    if (
        not isinstance(reported, dict)
        or any(type(count) is not int for count in reported.values())
        or reported != counts
        or counts["fail"] != 0
    ):
        raise ValueError(f"Doctor check counts {reported!r} do not confirm zero failures: {counts}")

    local = checks.get("workspace", {})
    details = local.get("details")
    location = details.get("path") if isinstance(details, dict) else None
    if (
        local.get("status") != "ok"
        or not isinstance(details, dict)
        or details.get("source") != "local"
        or details.get("exists") is not True
        or not isinstance(location, str)
        or Path(location) != workspace
    ):
        raise ValueError(f"Doctor did not check the initialized local Workspace {workspace}")
    network = checks.get("network", {})
    details = network.get("details")
    if network.get("status") != "ok" or not isinstance(details, dict) or details.get("url") != url:
        raise ValueError(f"Doctor did not report a successful network check for {url}")
    if report.get("status") != ("warn" if counts["warn"] else "ok"):
        raise ValueError("Doctor status does not match its check counts")


def _doctor(linx: Path, workspace: Path, env: dict[str, str], version: str) -> object:
    workspace = workspace.resolve()
    initialized = json.loads(_run([str(linx), "init"], workspace, timeout=30, env=env))
    root = initialized.get("workspace") if isinstance(initialized, dict) else None
    marker = initialized.get("settings_file") if isinstance(initialized, dict) else None
    if (
        not isinstance(initialized, dict)
        or initialized.get("global") is not False
        or not isinstance(root, str)
        or Path(root) != workspace
        or not isinstance(marker, str)
        or Path(marker).parent != workspace
        or not Path(marker).is_file()
    ):
        raise ValueError(f"linx init did not create a local Workspace at {workspace}")
    with _FixtureServer() as fixture:
        thread = Thread(target=fixture.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{fixture.server_port}/"
            output = _run(
                [str(linx), "doctor", "--format", "json", "--url", url],
                workspace,
                timeout=60,
                env=env,
            )
            if not fixture.connected.wait(timeout=2):
                raise ValueError("Doctor did not connect to its loopback fixture")
        finally:
            fixture.shutdown()
            thread.join()
    report = json.loads(output)
    _verify_doctor(report, version, workspace, url)
    return report


def _smoke(wheel: Path, expected_digest: str, tag: str, python_line: str) -> None:
    if re.fullmatch(r"v[0-9][0-9a-z.!+]*", tag) is None:
        raise ValueError(f"invalid release tag {tag!r}")
    if re.fullmatch(r"3\.[0-9]+", python_line) is None:
        raise ValueError(f"expected a Python major.minor line, got {python_line!r}")
    with wheel.open("rb") as file:
        digest = file_digest(file, "sha256").hexdigest()
    if digest != expected_digest:
        raise ValueError(f"{wheel.name}: expected wheel SHA-256 {expected_digest}, found {digest}")

    uv = shutil.which("uv")
    if uv is None:
        raise ValueError("uv is required for the installed-wheel smoke")

    version = tag[1:]
    with tempfile.TemporaryDirectory(prefix="openlinx-smoke-") as temp:
        scratch = Path(temp)
        venv = scratch / "installed wheel"
        workspace = scratch / "Workspace"
        home = scratch / "home"
        workspace.mkdir()
        home.mkdir()
        _run([uv, "--no-config", "venv", "--python", python_line, str(venv)], scratch, timeout=120)
        windows = os.name == "nt"
        launchers = venv / ("Scripts" if windows else "bin")
        python = launchers / ("python.exe" if windows else "python")
        linx = launchers / ("linx.exe" if windows else "linx")
        env = _cli_environment(linx, home)
        installed_python = (
            _run(
                [str(python), "-I", "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                workspace,
                timeout=30,
                env=env,
            )
            .decode("ascii")
            .strip()
        )
        if installed_python != python_line:
            raise ValueError(f"expected installed Python {python_line}, found {installed_python}")

        _run(
            [uv, "--no-config", "pip", "install", "--python", str(python), str(wheel)],
            scratch,
            timeout=180,
        )
        line = _run([str(linx), "--version"], workspace, timeout=30, env=env)
        expected = f"OpenLinx {version}\n"
        if line != expected.encode("ascii"):
            raise ValueError(f"expected installed version {expected!r}, got {line!r}")
        print(
            f"{sys.platform} Python {installed_python}, {wheel.name} SHA-256 {digest}: {line!r}",
            flush=True,
        )
        print(json.dumps(_doctor(linx, workspace, env, version), ensure_ascii=True))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--wheel-sha256", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--python", required=True)
    args = parser.parse_args()
    try:
        _smoke(args.wheel.absolute(), args.wheel_sha256, args.tag, args.python)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
