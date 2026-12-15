"""Measure Doctor against real loopback connections and the OS probe boundaries."""

import asyncio
import errno
import os
import socket
import ssl
import sys
from pathlib import Path
from select import select
from typing import Any
from urllib.parse import urlsplit

import pytest
import trustme

from tests.fixture_site.hosts import FixtureResolver
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.fixture_site.server import ServerHandle
from tests.support.cli import CliResult, run_cli
from tests.support.network import closed_port
from tests.support.proxy import StartProxy

pytestmark = pytest.mark.usefixtures("doctor_cwd")

# Keep the real DNS worker and replace only its native hostname lookup with a local mapping.
_LOOPBACK_DNS = """
import runpy, socket, sys

sys.argv = sys.argv[1:]
lookup = socket.getaddrinfo

def getaddrinfo(host, *args, **kwargs):
    assert host == "site.test", host
    return lookup("127.0.0.1", *args, **kwargs)

socket.getaddrinfo = getaddrinfo
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _check(result: CliResult, check_id: str) -> dict[str, Any]:
    (check,) = [row for row in result.json()["checks"] if row["id"] == check_id]
    assert isinstance(check, dict)
    return check


def test_connections_only_to_the_target(
    fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = fixture_site(Site({"/": Page(body="fixture")}))
    url = site.url("/")
    addresses: list[tuple[str, int]] = []
    connect = asyncio.open_connection

    async def record(host: str, port: int, **kwargs: Any) -> Any:
        addresses.append((host, port))
        return await connect(host, port, **kwargs)

    monkeypatch.setattr(asyncio, "open_connection", record)
    result = run_cli("doctor", "--url", url)

    assert (result.exit_code, result.stderr) == (0, b"")
    network = _check(result, "network")
    assert (network["status"], network["details"]["url"]) == ("ok", url)
    assert network["details"]["proxy"] == {"source": "none", "url": None}
    assert network["details"]["elapsed_ms"] >= 0
    assert addresses == [("127.0.0.1", urlsplit(url).port)]
    assert site.requests == ()
    tls = _check(result, "tls")
    assert tls["status"] == "warn"
    assert "not checked" in tls["message"]


def test_a_failed_check() -> None:
    result = run_cli("doctor", "--url", f"http://127.0.0.1:{closed_port()}/")

    assert result.exit_code == 1
    (error,) = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "doctor_checks_failed")
    assert "network" in error["message"]


def test_overall_status_is_the_worst_check_status() -> None:
    result = run_cli("doctor", "--url", f"http://127.0.0.1:{closed_port()}/")
    assert result.json()["status"] == "fail"


def test_report_still_printed_on_failure() -> None:
    result = run_cli("doctor", "--url", f"http://127.0.0.1:{closed_port()}/")
    assert len(result.json()["checks"]) == 11


def test_local_fixture_site_reachable(doctor_url: str) -> None:
    result = run_cli("doctor", "--url", doctor_url)
    network = _check(result, "network")
    assert (network["status"], network["details"]["url"]) == ("ok", doctor_url)


def test_direct_target_is_resolved_and_connected(
    fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = fixture_site(Site({}))
    port = urlsplit(site.base_url).port
    assert port is not None
    spawned: list[tuple[str, ...]] = []
    native_spawn = asyncio.create_subprocess_exec

    async def spawn(executable: str, *args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        assert args[:2] == ("-I", "-S")
        assert Path(args[2]).name == "_dns_worker.py"
        spawned.append(args[3:])
        return await native_spawn(executable, *args[:2], "-c", _LOOPBACK_DNS, *args[2:], **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    result = run_cli("doctor", "--url", f"http://site.test:{port}/")

    assert result.exit_code == 0
    assert _check(result, "network")["status"] == "ok"
    assert spawned == [("site.test", str(port))]
    assert site.requests == ()


def test_warnings_keep_exit_code_0(doctor_url: str) -> None:
    result = run_cli("doctor", "--url", doctor_url)
    assert (result.exit_code, result.stderr) == (0, b"")
    assert (_check(result, "tls")["status"], result.json()["status"]) == ("warn", "warn")


def test_refused_connection() -> None:
    result = run_cli("doctor", "--url", f"http://127.0.0.1:{closed_port()}/")
    network = _check(result, "network")
    assert network["status"] == "fail"
    assert "network_access = true" in network["hint"]
    assert network["details"]["error"]


def test_not_checked_after_a_network_failure() -> None:
    result = run_cli("doctor", "--url", f"https://127.0.0.1:{closed_port()}/")
    tls = _check(result, "tls")
    assert tls["status"] == "warn"
    assert "not checked" in tls["message"]


@pytest.mark.parametrize("signal", [False, True])
def test_codex_sandbox(monkeypatch: pytest.MonkeyPatch, signal: bool) -> None:
    async def denied(*args: Any, **kwargs: Any) -> Any:
        raise ConnectionRefusedError("refused") if signal else PermissionError("denied")

    monkeypatch.setenv("CODEX_SANDBOX_NETWORK_DISABLED", "1" if signal else "0")
    monkeypatch.setattr(asyncio, "open_connection", denied)

    result = run_cli("doctor", "--url", "http://127.0.0.1:8000/")

    assert result.exit_code == 1
    network = _check(result, "network")
    assert network["status"] == "fail"
    assert "Codex" in network["message"]
    assert "disabled network access" in network["message"]


@pytest.mark.parametrize("configured", [False, True])
def test_proxy_from_the_environment_is_reported_and_redacted(
    fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch, configured: bool
) -> None:
    proxy = fixture_site(Site({}))
    port = urlsplit(proxy.url("/")).port
    target = "http://site.test/"
    route = f"http://alice:s3cret@127.0.0.1:{port}"
    if configured:
        (Path.cwd() / "openlinx.toml").write_text(f'[crawl]\nproxy = "{route}"\n')
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("NO_PROXY", "site.test")
    else:
        monkeypatch.setenv("HTTP_PROXY", route)

    result = run_cli("doctor", "--url", target)

    assert (result.exit_code, result.stderr) == (0, b"")
    assert b"s3cret" not in result.stdout
    network = _check(result, "network")
    assert network["status"] == "ok"
    assert network["details"]["proxy"] == {
        "source": "settings" if configured else "env",
        "url": f"http://alice:***@127.0.0.1:{port}",
    }
    assert proxy.requests == ()


@pytest.mark.parametrize("fallback", ["direct", "environment", "unreadable", "unreadable_implicit"])
def test_unknown_workspace_route_opens_no_connection(
    monkeypatch: pytest.MonkeyPatch, fallback: str
) -> None:
    if fallback == "unreadable_implicit" and os.sep != "\\":
        # Keep a literal backslash in the path on POSIX as well.
        folder = Path.cwd() / r"work\site"
        folder.mkdir()
        monkeypatch.chdir(folder)
    settings = Path.cwd() / "openlinx.toml"
    with socket.socket() as origin, socket.socket() as proxy:
        for listener in (origin, proxy):
            listener.bind(("127.0.0.1", 0))
            listener.listen()
        origin_url = f"http://127.0.0.1:{origin.getsockname()[1]}/"
        proxy_url = f"http://127.0.0.1:{proxy.getsockname()[1]}"
        configured = f'[crawl]\nproxy = "{proxy_url}"\n'
        settings.write_text(configured, encoding="utf-8")
        if fallback == "environment":
            monkeypatch.setenv("HTTP_PROXY", proxy_url)
        workspace_args = () if fallback == "unreadable_implicit" else ("--workspace", ".")
        args = ("doctor", "--url", origin_url, *workspace_args)

        control = run_cli(*args)
        assert control.exit_code == 0, control.stderr
        assert _check(control, "network")["details"]["proxy"]["source"] == "settings"
        assert select([origin, proxy], [], [], 0)[0] == [proxy]
        client, _ = proxy.accept()
        client.close()

        if fallback.startswith("unreadable"):
            stat = os.stat

            def deny_settings_stat(
                path: str | bytes | int | os.PathLike[str] | os.PathLike[bytes],
                *,
                dir_fd: int | None = None,
                follow_symlinks: bool = True,
            ) -> os.stat_result:
                if not isinstance(path, int) and Path(os.fsdecode(path)) == settings:
                    raise PermissionError(errno.EACCES, "Access denied", str(settings))
                return stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

            monkeypatch.setattr(os, "stat", deny_settings_stat)
        else:
            settings.write_text(configured + "concurrency = 0\n", encoding="utf-8")
        result = run_cli(*args)

        assert select([origin, proxy], [], [], 0)[0] == [], "Doctor attempted an unknown route"

    report = result.json()
    assert (result.exit_code, report["status"], len(report["checks"])) == (1, "fail", 11)
    (error,) = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "doctor_checks_failed")
    workspace = _check(result, "workspace")
    assert workspace["status"] == "fail"
    if fallback == "unreadable_implicit":
        assert workspace["details"] == {"path": None, "source": None, "exists": None}
        assert str(settings) in workspace["message"]
        assert "access denied" in workspace["message"].casefold()
    assert _check(result, "wal")["details"] == {"setting": None, "journal_mode": None}
    network = _check(result, "network")
    assert network["status"] == "warn"
    assert "workspace" in (network["hint"] or "").lower()
    assert network["details"] == {
        "url": origin_url,
        "elapsed_ms": None,
        "proxy": {"source": None, "url": None},
    }
    assert _check(result, "tls")["status"] == "warn"
    assert "not checked" in _check(result, "tls")["message"]


def test_a_blocked_data_directory_does_not_hide_the_configured_proxy() -> None:
    (Path.cwd() / ".openlinx").write_bytes(b"occupied")
    with socket.socket() as proxy:
        proxy.bind(("127.0.0.1", 0))
        proxy.listen()
        proxy_url = f"http://127.0.0.1:{proxy.getsockname()[1]}"
        (Path.cwd() / "openlinx.toml").write_text(
            f'[crawl]\nproxy = "{proxy_url}"\n', encoding="utf-8"
        )
        result = run_cli("doctor", "--url", f"http://127.0.0.1:{closed_port()}/")

        assert select([proxy], [], [], 0)[0] == [proxy]
    assert result.exit_code == 1
    assert _check(result, "workspace")["status"] == "fail"
    assert _check(result, "network")["details"]["proxy"] == {
        "source": "settings",
        "url": proxy_url,
    }


def test_no_proxy_excludes_target(fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch) -> None:
    site = fixture_site(Site({}))
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{closed_port()}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    result = run_cli("doctor", "--url", site.url("/"))

    assert result.exit_code == 0
    assert _check(result, "network")["details"]["proxy"] == {"source": "none", "url": None}


@pytest.fixture
def tls_origin(fixture_site: StartSite) -> tuple[ServerHandle, trustme.CA]:
    ca = trustme.CA()
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("127.0.0.1").configure_cert(server)
    return fixture_site(Site({}), server), ca


def test_untrusted_certificate(tls_origin: tuple[ServerHandle, trustme.CA]) -> None:
    site, _ = tls_origin
    result = run_cli("doctor", "--url", site.url("/"))
    assert result.exit_code == 1
    assert _check(result, "network")["status"] == "ok"
    tls = _check(result, "tls")
    assert tls["status"] == "fail"
    assert tls["details"]["trust_source"] == "system"
    assert tls["details"]["error_kind"] == "certificate_verify_failed"
    assert tls["details"]["error"]
    assert site.requests == ()


def test_trusted_certificate(
    tls_origin: tuple[ServerHandle, trustme.CA], monkeypatch: pytest.MonkeyPatch
) -> None:
    site, ca = tls_origin
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ca.configure_trust(client)
    monkeypatch.setattr("truststore.SSLContext", lambda _protocol: client)
    result = run_cli("doctor", "--url", site.url("/"))
    assert result.exit_code == 0
    assert _check(result, "network")["status"] == "ok"
    tls = _check(result, "tls")
    assert (tls["status"], tls["details"]["trust_source"]) == ("ok", "system")
    assert site.requests == ()


def test_bundled_fallback(
    tls_origin: tuple[ServerHandle, trustme.CA], monkeypatch: pytest.MonkeyPatch
) -> None:
    site, _ = tls_origin
    monkeypatch.setitem(sys.modules, "truststore", None)
    result = run_cli("doctor", "--url", site.url("/"))
    assert result.exit_code == 1
    tls = _check(result, "tls")
    assert tls["status"] == "fail"
    assert tls["details"]["trust_source"] == "bundled"
    assert tls["details"]["error_kind"] == "certificate_verify_failed"


def test_no_trust_source_at_all(
    tls_origin: tuple[ServerHandle, trustme.CA], monkeypatch: pytest.MonkeyPatch
) -> None:
    site, _ = tls_origin
    monkeypatch.setitem(sys.modules, "truststore", None)
    monkeypatch.setattr("certifi.where", lambda: "absent-ca-bundle.pem")
    result = run_cli("doctor", "--url", site.url("/"))
    assert result.exit_code == 1
    tls = _check(result, "tls")
    assert tls["status"] == "fail"
    assert tls["details"]["trust_source"] is None
    assert tls["details"]["error_kind"] == "handshake_failed"


@pytest.mark.parametrize("tls_to_proxy", [False, True], ids=["http-proxy", "https-proxy"])
def test_default_target(
    fixture_site: StartSite,
    fixture_proxy: StartProxy,
    monkeypatch: pytest.MonkeyPatch,
    tls_to_proxy: bool,
) -> None:
    ca = trustme.CA()
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("example.com").configure_cert(server)
    origin = fixture_site(Site({}), server)
    resolver = FixtureResolver({("example.com", 443): origin})
    proxy_tls = None
    if tls_to_proxy:
        proxy_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ca.issue_cert("127.0.0.1").configure_cert(proxy_tls)
    proxy = fixture_proxy(resolver, auth=("alice", "test-secret"), tls=proxy_tls)
    monkeypatch.setenv("HTTPS_PROXY", proxy.url.replace("://", "://alice:test-secret@"))
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ca.configure_trust(client)
    monkeypatch.setattr("truststore.SSLContext", lambda _protocol: client)

    result = run_cli("doctor")

    tls = _check(result, "tls")
    assert tls["status"] == "ok", tls
    assert (result.exit_code, result.stderr) == (0, b"")
    assert b"test-secret" not in result.stdout
    assert _check(result, "network")["details"]["url"] == "https://example.com/"
    (tunnel,) = proxy.connect_requests
    assert (tunnel.method, tunnel.target) == ("CONNECT", "example.com:443")
    assert tunnel.headers["Proxy-Authorization"].startswith("Basic ")
    assert resolver.lookups == ("example.com",)
    assert proxy.requests == ()
    assert origin.requests == ()
