"""Exercise the release checks against disposable Git repositories."""

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import zipfile
from hashlib import sha256
from pathlib import Path

import pytest
import yaml

from openlinx import __version__
from scripts import release, smoke_release
from tests.support.cli import PROCESS_TIMEOUT, REPO_ROOT
from tests.support.processes import python_command


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Release Test", "-c", "user.email=release@example.test", *args],
        cwd=repo,
        capture_output=True,
        check=True,
        timeout=PROCESS_TIMEOUT,
    )
    return result.stdout.decode("utf-8").strip()


def _commit(repo: Path, version: str, message: str) -> str:
    (repo / "pyproject.toml").write_text(
        f'[project]\nname = "openlinx"\nversion = "{version}"\n', encoding="utf-8"
    )
    _git(repo, "add", "pyproject.toml")
    _git(repo, "commit", "--allow-empty", "--no-gpg-sign", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _release(
    repo: Path, *args: str, timeout: int = PROCESS_TIMEOUT, offline: bool = False
) -> subprocess.CompletedProcess[str]:
    command = python_command(str(REPO_ROOT / "scripts/release.py"), *args)
    environment = (
        {
            **os.environ,
            **(command.env or {}),
            "UV_OFFLINE": "1",
            "UV_CACHE_DIR": str(repo.parent / "empty cache"),
        }
        if offline
        else command.env
    )
    return subprocess.run(
        command.argv,
        cwd=repo,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def _reports_value(stderr: str, label: str, value: str) -> None:
    assert re.search(rf"\b{label}(?: is)?[ :=]+['\"]?{re.escape(value)}\b", stderr), stderr


@pytest.mark.parametrize("version", ["0.1.0rc2", "0.1.0rc1"], ids=["mismatched", "matching"])
def test_mismatched_tag_fails_verification(tmp_path: Path, version: str) -> None:
    repo = _repository(tmp_path / "project")
    source = _commit(repo, version, "source")
    _git(repo, "tag", "v0.1.0rc1")
    _git(repo, "push", "origin", "refs/tags/v0.1.0rc1")

    result = _release(repo, "verify-source", "--tag", "v0.1.0rc1", "--event-sha", source)

    if version == "0.1.0rc2":
        assert result.returncode == 1, result.stderr
        _reports_value(result.stderr, r"tag", "v0.1.0rc1")
        _reports_value(result.stderr, r"(?:project\.)?version", "0.1.0rc2")
    else:
        assert result.returncode == 0, result.stderr


def _record(bundle: Path, source_sha: str) -> Path:
    bundle.mkdir()
    digests = {}
    for filename in ["openlinx-0.1.0rc1-py3-none-any.whl", "openlinx-0.1.0rc1.tar.gz"]:
        contents = f"{filename} built from {source_sha}".encode()
        (bundle / filename).write_bytes(contents)
        digests[filename] = sha256(contents).hexdigest()
    record = bundle / "build.json"
    record.write_text(json.dumps({"source_sha": source_sha, "sha256": digests}), encoding="utf-8")
    return record


@pytest.mark.parametrize("input_from_neighbour", ["checkout", "record", None])
def test_same_package_version_cannot_hide_a_source_mismatch(
    tmp_path: Path, input_from_neighbour: str | None
) -> None:
    repo = _repository(tmp_path / "project")
    expected = _commit(repo, "0.1.0rc1", "tagged")
    _git(repo, "tag", "v0.1.0rc1")
    _git(repo, "push", "origin", "refs/tags/v0.1.0rc1")
    neighbour = _commit(repo, "0.1.0rc1", "neighbour")
    assert expected != neighbour
    _git(
        repo, "checkout", "--detach", neighbour if input_from_neighbour == "checkout" else expected
    )
    bundled_source = neighbour if input_from_neighbour else expected
    record = _record(tmp_path / "bundle", bundled_source)

    prebuild = _release(repo, "verify-source", "--tag", "v0.1.0rc1", "--event-sha", expected)
    if input_from_neighbour == "checkout":
        assert prebuild.returncode == 1, prebuild.stderr
        _reports_value(prebuild.stderr, r"expected(?: source SHA)?", expected)
        _reports_value(prebuild.stderr, r"(?:found|actual) checkout", neighbour)
        assert prebuild.stdout == ""
        return
    assert prebuild.returncode == 0, prebuild.stderr
    assert prebuild.stdout.strip() == expected

    handoff = _release(repo, "verify-record", "--source-sha", expected, "--record", str(record))
    if input_from_neighbour == "record":
        assert handoff.returncode == 1, handoff.stderr
        assert "record" in handoff.stderr
        _reports_value(handoff.stderr, r"expected(?: source SHA)?", expected)
        _reports_value(handoff.stderr, r"(?:found|actual)(?: source SHA)?", neighbour)
    else:
        assert handoff.returncode == 0, handoff.stderr


def _repository(path: Path) -> Path:
    path.mkdir()
    checkout = path / "checkout"
    origin = path / "origin.git"
    _git(path, "init", "--quiet", str(checkout))
    _git(path, "init", "--quiet", "--bare", str(origin))
    _git(checkout, "remote", "add", "origin", str(origin))
    return checkout


def test_skill_sources_are_normalized_as_text_with_lf(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "project")
    shutil.copyfile(REPO_ROOT / ".gitattributes", repo / ".gitattributes")
    names = ("skills/openlinx/SKILL.md", "skills/openlinx/references/commands.md")

    for name in names:
        source = repo / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"first\r\nsecond\r\n")
    _git(repo, "config", "core.autocrlf", "true")
    _git(repo, "add", ".gitattributes", *names)

    assert _git(repo, "check-attr", "--cached", "text", "eol", "--", *names).splitlines() == [
        f"{name}: {attribute}: {value}"
        for name in names
        for attribute, value in (("text", "set"), ("eol", "lf"))
    ]
    (repo / "expected.txt").write_bytes(b"first\nsecond\n")
    expected = _git(repo, "hash-object", "--no-filters", "expected.txt")
    for name in names:
        assert _git(repo, "rev-parse", f":{name}") == expected


@pytest.mark.parametrize("kind", ["lightweight", "annotated"])
def test_a_moved_tag_cannot_change_the_source_of_a_release_run(tmp_path: Path, kind: str) -> None:
    publisher = _repository(tmp_path / "publisher")
    origin = publisher.parent / "origin.git"
    tag = "v0.1.0rc1"
    ref = f"refs/tags/{tag}"
    expected = _commit(publisher, "0.1.0rc1", "at the triggering push")
    if kind == "annotated":
        _git(publisher, "tag", "--annotate", "--message", "release", tag)
    else:
        _git(publisher, "tag", tag)
    _git(publisher, "push", "origin", "HEAD:refs/heads/candidate", ref)
    event_sha = _git(publisher, "rev-parse", ref)

    checkout = tmp_path / "build checkout"
    checkout.mkdir()
    _git(checkout, "init", "--quiet")
    _git(checkout, "remote", "add", "origin", str(origin))
    _git(checkout, "fetch", "--no-tags", "origin", "refs/heads/candidate")
    _git(checkout, "checkout", "--detach", "FETCH_HEAD")
    assert _git(checkout, "tag", "--list") == ""
    if kind == "annotated":
        objects = _git(checkout, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)")
        assert event_sha not in objects.splitlines()
    source_args = ("verify-source", "--tag", tag, "--event-sha", event_sha)
    unchanged = _release(checkout, *source_args)
    assert unchanged.returncode == 0, unchanged.stderr
    assert unchanged.stdout.strip() == expected

    neighbour = _commit(publisher, "0.1.0rc1", "after the triggering push")
    _git(publisher, "tag", "--force", tag, neighbour)
    _git(publisher, "push", "origin", "HEAD:refs/heads/candidate", f"+{ref}")
    _git(checkout, "fetch", "origin", "refs/heads/candidate")
    _git(checkout, "checkout", "--detach", neighbour)
    _git(checkout, "tag", tag, expected)
    record = _record(tmp_path / "neighbour bundle", neighbour)
    record_bytes = record.read_bytes()
    matching_neighbour = _release(
        checkout, "verify-record", "--source-sha", neighbour, "--record", str(record)
    )
    assert matching_neighbour.returncode == 0, matching_neighbour.stderr

    moved = _release(checkout, *source_args)
    assert moved.returncode == 1, moved.stderr
    assert "origin" in moved.stderr
    assert tag in moved.stderr
    _reports_value(moved.stderr, r"expected(?: source SHA)?", expected)
    _reports_value(moved.stderr, r"(?:found|actual) origin tag target", neighbour)
    assert moved.stdout == ""
    assert record.read_bytes() == record_bytes

    _git(checkout, "checkout", "--detach", expected)
    stale_local_tag = _release(checkout, *source_args)
    assert stale_local_tag.returncode == 1, stale_local_tag.stderr
    assert "origin" in stale_local_tag.stderr
    assert neighbour in stale_local_tag.stderr


def test_a_missing_remote_tag_rejects_the_cached_local_tag(tmp_path: Path) -> None:
    checkout = _repository(tmp_path / "project")
    expected = _commit(checkout, "0.1.0rc1", "source")
    _git(checkout, "tag", "v0.1.0rc1")
    lookalike = "refs/heads/refs/tags/v0.1.0rc1"
    origin = checkout.parent / "origin.git"
    _git(checkout, "push", "origin", "refs/tags/v0.1.0rc1")
    _git(origin, "update-ref", lookalike, expected)
    _git(origin, "update-ref", "-d", "refs/tags/v0.1.0rc1")

    result = _release(checkout, "verify-source", "--tag", "v0.1.0rc1", "--event-sha", expected)

    assert result.returncode == 1, result.stderr
    assert "origin" in result.stderr
    assert "v0.1.0rc1" in result.stderr
    assert expected in result.stderr
    assert result.stdout == ""


def test_an_unknown_event_object_cannot_resolve_as_a_branch(tmp_path: Path) -> None:
    checkout = _repository(tmp_path / "project")
    expected = _commit(checkout, "0.1.0rc1", "source")
    unknown = "a" * 64 if len(expected) == 40 else "a" * 40
    _git(checkout, "tag", "v0.1.0rc1")
    lookalike = f"refs/heads/{unknown}"
    _git(checkout, "update-ref", lookalike, expected)
    _git(checkout, "push", "origin", "refs/tags/v0.1.0rc1", lookalike)

    result = _release(checkout, "verify-source", "--tag", "v0.1.0rc1", "--event-sha", unknown)

    assert result.returncode == 1, result.stderr
    assert "event" in result.stderr
    assert unknown in result.stderr
    assert result.stdout == ""


def test_a_deletion_event_cannot_release_a_recreated_tag(tmp_path: Path) -> None:
    checkout = _repository(tmp_path / "project")
    expected = _commit(checkout, "0.1.0rc1", "source")
    _git(checkout, "tag", "v0.1.0rc1")
    _git(checkout, "push", "origin", "refs/tags/v0.1.0rc1")
    _git(checkout, "push", "origin", "--delete", "refs/tags/v0.1.0rc1")
    _git(checkout, "push", "origin", "refs/tags/v0.1.0rc1")

    args = ("verify-source", "--tag", "v0.1.0rc1", "--event-sha", expected)
    unchanged = _release(checkout, *args)
    assert unchanged.returncode == 0, unchanged.stderr
    assert unchanged.stdout.strip() == expected

    deleted = _release(checkout, *args, "--event-deleted")
    assert deleted.returncode == 1, deleted.stderr
    assert "deletion event" in deleted.stderr
    assert "v0.1.0rc1" in deleted.stderr
    assert deleted.stdout == ""


def _build_checkout(path: Path) -> tuple[Path, str]:
    repo = _repository(path)
    package = repo / "src" / "openlinx"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('"""Release fixture."""\n', encoding="utf-8")
    (package / "payload.py").write_bytes(b"release_content = 42\n")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "openlinx"\nversion = "0.1.0rc1"\n'
        '[build-system]\nrequires = ["uv_build==0.12.24"]\nbuild-backend = "uv_build"\n',
        encoding="utf-8",
    )
    _git(repo, "add", "pyproject.toml", "src")
    _git(repo, "commit", "--no-gpg-sign", "-m", "source")
    source = _git(repo, "rev-parse", "HEAD")
    _git(repo, "tag", "v0.1.0rc1")
    _git(repo, "push", "origin", "refs/tags/v0.1.0rc1")
    return repo, source


def _build(
    repo: Path, source: str, output: Path, *, backend: str = "0.12.24"
) -> subprocess.CompletedProcess[str]:
    return _release(
        repo,
        "build",
        "--tag",
        "v0.1.0rc1",
        "--event-sha",
        source,
        "--backend-version",
        backend,
        "--out-dir",
        str(output),
        timeout=120,
        offline=True,
    )


def test_release_archive_restores_a_commit_from_an_alternate_object_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, source = _build_checkout(tmp_path / "source repo")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.chdir(repo)

    checkout = release._build_archive("git", source, scratch)

    alternates = scratch / "archive.git" / "objects" / "info" / "alternates"
    objects = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects"))
    assert alternates.read_bytes() == (objects.as_posix() + "\n").encode("utf-8")
    assert (checkout / "src" / "openlinx" / "payload.py").read_bytes() == b"release_content = 42\n"


def test_release_artifacts_agree_with_the_tag(tmp_path: Path) -> None:
    repo, source = _build_checkout(tmp_path / "project")
    output = tmp_path / "release bundle"

    built = _build(repo, source, output)

    assert built.returncode == 0, built.stderr
    record = json.loads(built.stdout)
    assert json.loads((output / "build.json").read_text(encoding="utf-8")) == record
    assert record["source_sha"] == source
    assert sorted(path.name for path in output.iterdir()) == [
        "build.json",
        "openlinx-0.1.0rc1-py3-none-any.whl",
        "openlinx-0.1.0rc1.tar.gz",
    ]
    wheel = output / "openlinx-0.1.0rc1-py3-none-any.whl"
    sdist = output / "openlinx-0.1.0rc1.tar.gz"
    with zipfile.ZipFile(wheel) as archive:
        wheel_metadata = archive.read("openlinx-0.1.0rc1.dist-info/METADATA")
    with tarfile.open(sdist) as archive:
        metadata_file = archive.extractfile("openlinx-0.1.0rc1/PKG-INFO")
        assert metadata_file is not None
        with metadata_file:
            sdist_metadata = metadata_file.read()
    for metadata in (wheel_metadata, sdist_metadata):
        assert b"Name: openlinx" in metadata.splitlines()
        assert b"Version: 0.1.0rc1" in metadata.splitlines()
    assert record["sha256"] == {
        wheel.name: sha256(wheel.read_bytes()).hexdigest(),
        sdist.name: sha256(sdist.read_bytes()).hexdigest(),
    }


def test_a_different_build_backend_is_refused(tmp_path: Path) -> None:
    repo, source = _build_checkout(tmp_path / "project")
    output = tmp_path / "bundle"

    refused = _build(repo, source, output, backend="0.12.23")

    assert (refused.returncode, refused.stdout) == (1, "")
    assert "uv_build==0.12.23" in refused.stderr
    assert "0.12.24" in refused.stderr
    assert not output.exists()


def test_clean_rebuild_reproduces_the_artifact_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, source = _build_checkout(tmp_path / "project")
    timestamp = int(_git(repo, "show", "-s", "--format=%ct", source))
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"

    monkeypatch.setenv("SOURCE_DATE_EPOCH", "946684800")
    first = _build(repo, source, first_dir)
    (repo / "src" / "openlinx" / "payload.py").write_bytes(b"release_content = 85\n")
    (repo / ".git" / "info" / "attributes").write_text(
        "src/openlinx/payload.py export-ignore\n", encoding="utf-8"
    )
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1262304000")
    monkeypatch.setenv("UV_WORKING_DIR", str(repo))
    second = _build(repo, source, second_dir)

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    first_record = json.loads(first.stdout)
    assert json.loads(second.stdout) == first_record
    inputs = first_record["inputs"]
    assert inputs["source_date_epoch"] == timestamp
    assert inputs["build_backend"] == "uv_build==0.12.24"
    assert inputs["python"] == platform.python_version()
    assert inputs["platform"] == platform.platform()
    assert inputs["uv"].startswith("uv ")
    for filename in ("openlinx-0.1.0rc1-py3-none-any.whl", "openlinx-0.1.0rc1.tar.gz"):
        expected = first_record["sha256"][filename]
        assert sha256((first_dir / filename).read_bytes()).hexdigest() == expected
        assert sha256((second_dir / filename).read_bytes()).hexdigest() == expected
    with zipfile.ZipFile(second_dir / "openlinx-0.1.0rc1-py3-none-any.whl") as archive:
        assert archive.read("openlinx/payload.py") == b"release_content = 42\n"
    with tarfile.open(second_dir / "openlinx-0.1.0rc1.tar.gz") as archive:
        payload = archive.extractfile("openlinx-0.1.0rc1/src/openlinx/payload.py")
        assert payload is not None
        with payload:
            assert payload.read() == b"release_content = 42\n"


@pytest.fixture(scope="module")
def same_version_bundles(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    work = tmp_path_factory.mktemp("release-artifact-substitution")
    repo, source = _build_checkout(work / "project")
    original = work / "original"
    original_build = _build(repo, source, original)
    assert original_build.returncode == 0, original_build.stderr

    package = repo / "src" / "openlinx" / "__init__.py"
    package.write_text('"""Different code with the same package version."""\n', encoding="utf-8")
    _git(repo, "add", "src")
    _git(repo, "commit", "--no-gpg-sign", "-m", "same-version neighbour")
    neighbour = _git(repo, "rev-parse", "HEAD")
    assert neighbour != source
    _git(repo, "tag", "--force", "v0.1.0rc1")
    _git(repo, "push", "origin", "+refs/tags/v0.1.0rc1")
    other_bundle = work / "neighbour"
    other_build = _build(repo, neighbour, other_bundle)
    assert other_build.returncode == 0, other_build.stderr
    return original, other_bundle


def _bundle_args(
    record: Path,
    original: Path,
    *,
    build_source: str | None = None,
    command: str = "verify-bundle",
) -> tuple[str, ...]:
    wheel = original / "openlinx-0.1.0rc1-py3-none-any.whl"
    sdist = original / "openlinx-0.1.0rc1.tar.gz"
    source = json.loads((original / "build.json").read_text(encoding="utf-8"))["source_sha"]
    return (
        command,
        "--tag",
        "v0.1.0rc1",
        "--source-sha" if command == "verify-bundle" else "--event-sha",
        source,
        "--build-source-sha",
        source if build_source is None else build_source,
        "--wheel-sha256",
        sha256(wheel.read_bytes()).hexdigest(),
        "--sdist-sha256",
        sha256(sdist.read_bytes()).hexdigest(),
        "--record",
        str(record),
    )


@pytest.mark.parametrize(
    "filename", ["openlinx-0.1.0rc1-py3-none-any.whl", "openlinx-0.1.0rc1.tar.gz"]
)
def test_a_substituted_artifact_fails_verification(
    tmp_path: Path, same_version_bundles: tuple[Path, Path], filename: str
) -> None:
    original, neighbouring = same_version_bundles
    downloaded = shutil.copytree(original, tmp_path / "downloaded bundle")
    substituted = downloaded / filename
    record = downloaded / "build.json"
    expected = record.read_bytes()
    args = _bundle_args(record, original)

    good = _release(tmp_path, *args)
    assert good.returncode == 0, good.stderr
    assert (neighbouring / filename).read_bytes() != substituted.read_bytes()
    shutil.copyfile(neighbouring / filename, substituted)

    rejected = _release(tmp_path, *args)

    assert rejected.returncode == 1, rejected.stderr
    assert rejected.stdout == ""
    assert filename in rejected.stderr
    assert record.read_bytes() == expected


def test_matching_artifacts_cannot_authorize_the_wrong_build_source(
    tmp_path: Path, same_version_bundles: tuple[Path, Path]
) -> None:
    original, neighbouring = same_version_bundles
    record = original / "build.json"
    expected = json.loads(record.read_text(encoding="utf-8"))["source_sha"]
    wrong = json.loads((neighbouring / "build.json").read_text(encoding="utf-8"))["source_sha"]

    refused = _release(tmp_path, *_bundle_args(record, original, build_source=wrong))

    assert (refused.returncode, refused.stdout) == (1, "")
    _reports_value(refused.stderr, r"expected source SHA", expected)
    _reports_value(refused.stderr, r"found", wrong)


def test_a_rewritten_build_record_cannot_authorize_another_wheel(
    tmp_path: Path, same_version_bundles: tuple[Path, Path]
) -> None:
    original, neighbouring = same_version_bundles
    downloaded = shutil.copytree(original, tmp_path / "downloaded")
    record = downloaded / "build.json"
    filename = "openlinx-0.1.0rc1-py3-none-any.whl"
    args = _bundle_args(record, original)
    replacement = shutil.copyfile(neighbouring / filename, downloaded / filename)
    document = json.loads(record.read_text(encoding="utf-8"))
    document["sha256"][filename] = sha256(replacement.read_bytes()).hexdigest()
    record.write_text(json.dumps(document), encoding="utf-8")

    rejected = _release(tmp_path, *args)

    assert rejected.returncode == 1, rejected.stderr
    assert rejected.stdout == ""
    assert filename in rejected.stderr
    assert "build record" in rejected.stderr


@pytest.mark.parametrize("tag_change", [None, "moved", "deleted"])
def test_a_moved_or_missing_tag_blocks_publication(tmp_path: Path, tag_change: str | None) -> None:
    repo = _repository(tmp_path / "project")
    source = _commit(repo, "0.1.0rc1", "tagged")
    _git(repo, "tag", "v0.1.0rc1")
    _git(repo, "push", "origin", "refs/tags/v0.1.0rc1")
    neighbour = _commit(repo, "0.1.0rc1", "same-version neighbour")
    _git(repo, "checkout", "--detach", source)
    record = _record(tmp_path / "downloaded", source)
    output = tmp_path / "to publish"
    if tag_change == "moved":
        _git(repo, "push", "origin", f"+{neighbour}:refs/tags/v0.1.0rc1")
    elif tag_change == "deleted":
        _git(repo, "push", "origin", ":refs/tags/v0.1.0rc1")

    args = _bundle_args(record, record.parent, command="verify-publication")
    result = _release(repo, *args, "--out-dir", str(output))

    if tag_change is None:
        assert result.returncode == 0, result.stderr
        assert sorted(path.name for path in output.iterdir()) == [
            "openlinx-0.1.0rc1-py3-none-any.whl",
            "openlinx-0.1.0rc1.tar.gz",
        ]
        for path in output.iterdir():
            assert path.read_bytes() == (record.parent / path.name).read_bytes()
    else:
        assert result.returncode == 1, result.stderr
        assert "v0.1.0rc1" in result.stderr
        _reports_value(result.stderr, "expected source SHA", source)
        if tag_change == "moved":
            assert neighbour in result.stderr
        else:
            assert "missing from origin" in result.stderr
        assert not output.exists()


def test_a_bundle_rejects_an_extra_distribution(
    tmp_path: Path, same_version_bundles: tuple[Path, Path]
) -> None:
    original, _ = same_version_bundles
    downloaded = shutil.copytree(original, tmp_path / "downloaded")
    extra = downloaded / "openlinx-9.0.0.tar.gz"
    extra.write_bytes(b"Unverified distribution")

    rejected = _release(tmp_path, *_bundle_args(downloaded / "build.json", original))

    assert rejected.returncode == 1, rejected.stderr
    assert extra.name in rejected.stderr


@pytest.mark.parametrize("tag_change", ["moved", "deleted"])
@pytest.mark.parametrize("next_write", ["create", "wheel", "sdist", "edit", None])
def test_github_rechecks_the_current_tag_before_each_release_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, next_write: str | None, tag_change: str
) -> None:
    repo = _repository(tmp_path / "project")
    monkeypatch.chdir(repo)
    source = _commit(repo, "0.1.0rc1", "release source")
    _git(repo, "tag", "v0.1.0rc1")
    _git(repo, "push", "origin", "refs/tags/v0.1.0rc1")
    neighbour = _commit(repo, "0.1.0rc1", "neighbour")
    _git(repo, "checkout", "--detach", source)
    record = _record(tmp_path / "downloaded", source)
    digests = json.loads(record.read_text(encoding="utf-8"))["sha256"]
    bundle = release.Publication(
        tag="v0.1.0rc1", event_sha=source, build_source_sha=source, record=record, digests=digests
    )
    writes: list[str] = []
    assets: list[dict[str, str | int | None]] = []
    published = False
    interrupt_sdist = next_write is None
    order = ["create", "wheel", "sdist", "edit"]
    outcomes = {
        "moved": f"+{neighbour}:refs/tags/v0.1.0rc1",
        "deleted": ":refs/tags/v0.1.0rc1",
    }

    def github(*argv: str) -> str:
        nonlocal interrupt_sdist
        # This transport records remote release effects and reads every offered asset.
        if argv[-1] == "repos/openlinx/openlinx/rulesets?per_page=100":
            return '[ [{"id": 42, "target": "tag", "enforcement": "active"}] ]'
        if argv[-1] == "repos/openlinx/openlinx/rulesets/42":
            return json.dumps(
                {
                    "target": "tag",
                    "enforcement": "active",
                    "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
                    "rules": [{"type": "update"}, {"type": "deletion"}],
                }
            )
        if argv[0] == "api":
            return json.dumps(
                [
                    [
                        {
                            "draft": not published and "edit" not in writes,
                            "tag_name": "v0.1.0rc1",
                            "prerelease": True,
                            "target_commitish": "main",
                            "assets": assets,
                        }
                    ]
                    if writes
                    else []
                ]
            )
        assert argv[0] == "release"
        operation = argv[1]
        if operation == "create":
            assert "--verify-tag" in argv
            assert "--draft" in argv
            assert "--prerelease" in argv
        if operation == "upload":
            asset = Path(argv[3])
            if asset.suffix != ".whl" and interrupt_sdist:
                interrupt_sdist = False
                assets.append(
                    {"name": asset.name, "id": 91, "state": "starter", "size": 0, "digest": None}
                )
                raise ValueError("destination unavailable during sdist upload")
            assets.append(
                {
                    "name": asset.name,
                    "digest": "sha256:" + sha256(asset.read_bytes()).hexdigest(),
                    "state": "uploaded",
                }
            )
            operation = "wheel" if asset.suffix == ".whl" else "sdist"
        writes.append(operation)
        if len(writes) < len(order) and next_write == order[len(writes)]:
            _git(repo, "push", "origin", outcomes[tag_change])
        return ""

    if next_write == "create":
        _git(repo, "push", "origin", outcomes[tag_change])
    if next_write is None:
        with pytest.raises(ValueError, match="destination unavailable"):
            release.publish_github(bundle, "openlinx/openlinx", github)
        assert writes == ["create", "wheel"]
        original_digest = assets[0]["digest"]
        assets[0]["digest"] = "sha256:" + ("f" * 64)
        with pytest.raises(ValueError, match=r"wheel|\.whl"):
            release.publish_github(bundle, "openlinx/openlinx", github)
        assert writes == ["create", "wheel"]
        assets[0]["digest"] = original_digest
        published = True
        with pytest.raises(ValueError, match=r"\.tar\.gz.*differs from the build") as public:
            release.publish_github(bundle, "openlinx/openlinx", github)
        assert "remove" not in str(public.value)
        assert writes == ["create", "wheel"]
        published = False
        with pytest.raises(ValueError, match=r"empty starter asset.*\.tar\.gz.*91.*rerun"):
            release.publish_github(bundle, "openlinx/openlinx", github)
        assert writes == ["create", "wheel"]
        assert assets.pop() == {
            "name": "openlinx-0.1.0rc1.tar.gz",
            "id": 91,
            "state": "starter",
            "size": 0,
            "digest": None,
        }
        release.publish_github(bundle, "openlinx/openlinx", github)
        release.publish_github(bundle, "openlinx/openlinx", github)
        assert writes == order
        assert {asset["name"]: asset["digest"] for asset in assets} == {
            name: f"sha256:{digest}" for name, digest in digests.items()
        }
    else:
        with pytest.raises(ValueError, match=r"tag .*expected source SHA") as caught:
            release.publish_github(bundle, "openlinx/openlinx", github)
        message = str(caught.value)
        assert "v0.1.0rc1" in message
        _reports_value(message, "expected source SHA", source)
        assert (neighbour if tag_change == "moved" else "missing from origin") in message
        assert writes == order[: order.index(next_write)]


@pytest.mark.parametrize("draft", [True, False], ids=["draft", "public"])
@pytest.mark.parametrize(
    ("tag", "prerelease", "allowed"),
    [
        ("v0.1.0rc1", True, True),
        ("v0.1.0rc1", False, False),
        ("v0.1.0rc1", None, False),
        ("v0.1.0rc1", 1, False),
        ("v0.1.0", False, True),
        ("v0.1.0", True, False),
        ("v0.1.0+build.rc1", False, True),
    ],
)
def test_github_release_requires_the_prerelease_state_implied_by_its_tag(
    draft: bool, tag: str, prerelease: bool | int | None, allowed: bool
) -> None:
    document: dict[str, object] = {"tag_name": tag, "draft": draft, "assets": []}
    if prerelease is not None:
        document["prerelease"] = prerelease

    def github(*argv: str) -> str:
        assert argv[0] == "api"
        assert argv[-1] == "repos/openlinx/openlinx/releases?per_page=100"
        return json.dumps([[document]])

    if allowed:
        assert release._github_release("openlinx/openlinx", tag, github) == document
    else:
        with pytest.raises(ValueError, match=rf"{re.escape(tag)}.*prerelease"):
            release._github_release("openlinx/openlinx", tag, github)


@pytest.mark.parametrize(
    ("target", "enforcement", "excluded", "rules", "bypasses", "allowed"),
    [
        ("tag", "active", [], ["update", "deletion"], [], True),
        ("tag", "active", [], ["update"], [], False),
        ("tag", "active", [], ["deletion"], [], False),
        ("branch", "active", [], ["update", "deletion"], [], False),
        ("tag", "evaluate", [], ["update", "deletion"], [], False),
        ("tag", "active", ["refs/tags/v0.1.*"], ["update", "deletion"], [], False),
        ("tag", "active", ["refs/tags/**/v*"], ["update", "deletion"], [], False),
        ("tag", "active", ["refs/tags/archive/**/v*"], ["update", "deletion"], [], True),
        ("tag", "active", ["refs/tags/zzz[0-9]"], ["update", "deletion"], [], False),
        ("tag", "active", [], ["update", "deletion"], [{"actor_type": "Team"}], False),
    ],
)
def test_publication_requires_a_tag_ruleset_restricting_updates_and_deletion(
    target: str,
    enforcement: str,
    excluded: list[str],
    rules: list[str],
    bypasses: list[dict[str, str]],
    allowed: bool,
) -> None:
    def github(*argv: str) -> str:
        if argv[-1] == "repos/openlinx/openlinx/rulesets?per_page=100":
            return json.dumps([[{"id": 42, "target": target, "enforcement": enforcement}]])
        assert argv[-1] == "repos/openlinx/openlinx/rulesets/42"
        return json.dumps(
            {
                "target": target,
                "enforcement": enforcement,
                "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": excluded}},
                "rules": [{"type": rule} for rule in rules],
                "bypass_actors": bypasses,
            }
        )

    if allowed:
        release.verify_tag_rules("openlinx/openlinx", "v0.1.0rc1", github)
    else:
        with pytest.raises(ValueError, match=r"v0\.1\.0rc1.*updates and deletion"):
            release.verify_tag_rules("openlinx/openlinx", "v0.1.0rc1", github)


def test_installed_smoke_does_not_inherit_proxy_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:8123")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8124")
    monkeypatch.setenv("no_proxy", "unrelated.invalid")
    monkeypatch.setenv("All_Proxy", "http://127.0.0.1:8125")

    env = smoke_release._cli_environment(tmp_path / "installed wheel/linx", tmp_path)

    assert {name: value for name, value in env.items() if name.lower().endswith("_proxy")} == {
        "NO_PROXY": "127.0.0.1"
    }


@pytest.mark.parametrize(
    ("changed", "diagnostic"),
    [
        (None, None),
        ("missing marker", r"init.*Workspace"),
        ("other path", r"Doctor.*Workspace"),
        ("global fallback", r"Doctor.*Workspace"),
        ("missing checks", r"Doctor.*checks"),
        ("wrong counts", r"Doctor.*counts"),
        ("other URL", r"Doctor.*network"),
        ("network warning", r"Doctor.*network"),
    ],
)
def test_installed_doctor_checks_the_workspace_prepared_by_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str | None, diagnostic: str | None
) -> None:
    linx = Path(sys.executable).parent / ("linx.exe" if os.name == "nt" else "linx")
    workspace, home = tmp_path / "Workspace", tmp_path / "smoke-home"
    workspace.mkdir()
    home.mkdir()
    env = smoke_release._cli_environment(linx, home)
    run = subprocess.run

    def observe_command(
        command: list[str],
        *,
        cwd: Path,
        env: dict[str, str] | None,
        stdin: int,
        capture_output: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[bytes]:
        result = run(
            command,
            cwd=cwd,
            env=env,
            stdin=stdin,
            capture_output=capture_output,
            check=check,
            timeout=timeout,
        )
        assert result.returncode == 0, result.stderr
        if command[1] == "init":
            if changed == "missing marker":
                Path(json.loads(result.stdout)["settings_file"]).unlink()
            return result
        report = json.loads(result.stdout)
        checks = {item["id"]: item for item in report["checks"]}
        if changed == "other path":
            checks["workspace"]["details"]["path"] = str(home)
        elif changed == "global fallback":
            checks["workspace"]["details"]["source"] = "global"
        elif changed == "missing checks":
            del report["checks"]
        elif changed == "wrong counts":
            report["counts"]["ok"] += 1
        elif changed == "other URL":
            checks["network"]["details"]["url"] = "http://127.0.0.1:1/"
        elif changed == "network warning":
            checks["network"]["status"] = "warn"
            report["counts"]["ok"] -= 1
            report["counts"]["warn"] += 1
        return subprocess.CompletedProcess(command, 0, json.dumps(report).encode(), result.stderr)

    monkeypatch.setattr(subprocess, "run", observe_command)
    if diagnostic is None:
        report = smoke_release._doctor(linx, workspace, env, __version__)
        assert isinstance(report, dict)
        checks = {item["id"]: item for item in report["checks"]}
        assert checks["workspace"]["details"] == {
            "path": str(workspace.resolve()),
            "source": "local",
            "exists": True,
        }
        assert checks["network"]["status"] == "ok"
        assert checks["tls"]["status"] == "warn"
    else:
        with pytest.raises(ValueError, match=diagnostic):
            smoke_release._doctor(linx, workspace, env, __version__)


@pytest.mark.skipif(sys.platform != "linux", reason="the upload job runs on Ubuntu")
@pytest.mark.parametrize(
    ("changed", "diagnostic"),
    [
        (None, ""),
        ("record-source", "expected source SHA"),
        ("both-sources", "expected source SHA"),
        ("record-bytes", "original build record"),
        ("wheel", "openlinx-0.1.0rc1-py3-none-any.whl"),
        ("sdist", "openlinx-0.1.0rc1.tar.gz"),
        ("tag", "origin tag target"),
        ("checkout", "found checkout"),
        ("digest-line", "SHA-256 digest"),
        ("extra-file", "unexpected files"),
        ("bundle-link", "regular directory"),
        ("rewritten-digest", "original build record"),
    ],
)
def test_build_job_hands_off_only_the_verified_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str | None, diagnostic: str
) -> None:
    workflow = yaml.safe_load((REPO_ROOT / ".github/workflows/release.yml").read_text("utf-8"))
    assert workflow["defaults"]["run"]["shell"] == "bash"
    steps = workflow["jobs"]["build"]["steps"]
    [upload] = [step for step in steps if "actions/upload-artifact@" in step.get("uses", "")]
    step = steps[steps.index(upload) - 1]
    assert step["id"] == "bundle"
    for guarded in (step, upload):
        assert "if" not in guarded
        assert not guarded.get("continue-on-error")
    builds, compare, handoff = step["run"].partition("diff -r release-bundle release-rebuild\n")
    assert compare
    assert builds.count("scripts/release.py build ") == 2

    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    repo = _repository(tmp_path / "project")
    source = _commit(repo, "0.1.0rc1", "release source")
    neighbour = _commit(repo, "0.1.0rc1", "same-version neighbour")
    _git(repo, "checkout", "--detach", neighbour if changed == "checkout" else source)
    tag = "v0.1.0rc1"
    ref = f"refs/tags/{tag}"
    _git(repo, "tag", "--annotate", "--message", "release", tag, source)
    event = _git(repo, "rev-parse", ref)
    origin = repo.parent / "origin.git"
    _git(origin, "fetch", "--no-tags", str(repo), f"{ref}:{ref}")

    record = _record(
        repo / upload["with"]["path"], neighbour if changed == "both-sources" else source
    )
    wheel, sdist = "openlinx-0.1.0rc1-py3-none-any.whl", "openlinx-0.1.0rc1.tar.gz"
    build = json.loads(record.read_text(encoding="utf-8"))
    if changed == "digest-line":
        build["sha256"][wheel] += "\nsdist_sha256=unverified"
    original_record = json.dumps(build)
    record.write_text(original_record + "\n", encoding="utf-8", newline="\n")

    # The two builds and their comparison have finished when this run block starts.
    if changed == "tag":
        _git(origin, "fetch", "--no-tags", str(repo), neighbour)
        _git(origin, "update-ref", ref, neighbour)
    if changed == "record-source":
        shutil.rmtree(record.parent)
        _record(record.parent, neighbour)
    if changed == "record-bytes":
        record.write_text(original_record + " \n", encoding="utf-8")
    if changed in ("wheel", "sdist"):
        (record.parent / (wheel if changed == "wheel" else sdist)).write_bytes(b"different package")
    if changed == "extra-file":
        (record.parent / "extra").write_bytes(b"unexpected upload input")
    if changed == "bundle-link":
        target = record.parent.rename(repo / "other bundle")
        record.parent.symlink_to(target, target_is_directory=True)
    if changed == "rewritten-digest":
        replacement = b"other content attributed to the same SHA"
        (record.parent / wheel).write_bytes(replacement)
        build["sha256"][wheel] = sha256(replacement).hexdigest()
        record.write_text(json.dumps(build) + "\n", encoding="utf-8")

    (repo / "scripts").mkdir()
    shutil.copyfile(REPO_ROOT / "scripts/release.py", repo / "scripts/release.py")
    outputs = repo / "job output"
    outputs.write_bytes(b"existing=unchanged\n")
    upload_marker = repo / "upload reached"
    # uv only selects the test interpreter. The Bash and release command below are real.
    shell = (
        'uv() { [[ "$1 $2 $3" == "run --locked python" ]] && "$TEST_PYTHON" "${@:4}"; }\n'
        + handoff
        + '\nprintf "%s\\n" reached > "$TEST_UPLOAD"\n'
    )
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", shell],
        cwd=repo,
        env={
            **os.environ,
            "BASH_ENV": "",
            "GITHUB_REF_NAME": tag,
            "GITHUB_SHA": event,
            "GITHUB_OUTPUT": str(outputs),
            "TEST_PYTHON": sys.executable,
            "TEST_UPLOAD": str(upload_marker),
            "build_record": original_record,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=PROCESS_TIMEOUT,
    )

    if changed is None:
        assert result.returncode == 0, result.stderr
        assert upload_marker.read_text(encoding="utf-8") == "reached\n"
        assert outputs.read_text(encoding="utf-8").splitlines() == [
            "existing=unchanged",
            f"source_sha={source}",
            f"wheel_sha256={build['sha256'][wheel]}",
            f"sdist_sha256={build['sha256'][sdist]}",
        ]
    else:
        assert result.returncode == 1, (result.stderr, outputs.read_text(encoding="utf-8"))
        assert diagnostic in result.stderr
        if changed in ("record-source", "both-sources", "tag", "checkout"):
            assert source in result.stderr
            assert neighbour in result.stderr
        assert outputs.read_bytes() == b"existing=unchanged\n"
        assert not upload_marker.exists()


@pytest.mark.parametrize("changed", [None, "event", "source", "wheel", "sdist"])
def test_smoke_job_verifies_both_files_and_shas_before_install(
    tmp_path: Path, changed: str | None
) -> None:
    workflow = yaml.safe_load((REPO_ROOT / ".github/workflows/release.yml").read_text("utf-8"))
    assert workflow["defaults"]["run"]["shell"] == "bash"
    [run] = [
        step["run"]
        for step in workflow["jobs"]["smoke"]["steps"]
        if "scripts/smoke_release.py" in step.get("run", "")
    ]
    commands = run.replace("\\\n", "").splitlines()
    install = next(
        index for index, line in enumerate(commands) if "scripts/smoke_release.py" in line
    )
    preflight = [
        shlex.split(line.partition("scripts/release.py ")[2])
        for line in commands[:install]
        if "scripts/release.py verify-publication" in line
    ]
    assert len(preflight) == 1, "expected release.py verify-publication before wheel installation"
    [verify] = preflight

    repo = _repository(tmp_path / "project")
    source = _commit(repo, "0.1.0rc1", "release source")
    neighbour = _commit(repo, "0.1.0rc1", "same-version neighbour")
    _git(repo, "checkout", "--detach", source)
    _git(repo, "tag", "v0.1.0rc1")
    _git(repo, "push", "origin", "refs/tags/v0.1.0rc1")
    record = _record(repo / "release-bundle", source)
    wheel, sdist = "openlinx-0.1.0rc1-py3-none-any.whl", "openlinx-0.1.0rc1.tar.gz"
    digests = json.loads(record.read_text(encoding="utf-8"))["sha256"]
    inputs = {
        "$GITHUB_REF_NAME": "v0.1.0rc1",
        "$GITHUB_SHA": neighbour if changed == "event" else source,
        "$BUILD_SOURCE_SHA": neighbour if changed == "source" else source,
        "$BUILD_WHEEL_SHA256": digests[wheel],
        "$BUILD_SDIST_SHA256": digests[sdist],
    }
    if changed in ("wheel", "sdist"):
        (record.parent / (wheel if changed == "wheel" else sdist)).write_bytes(b"other artifact")

    result = _release(repo, *(inputs.get(argument, argument) for argument in verify))

    if changed is None:
        assert result.returncode == 0, result.stderr
    else:
        expected = {
            "event": "origin tag target",
            "source": "build output expected source SHA",
            "wheel": wheel,
            "sdist": sdist,
        }
        assert result.returncode == 1, result.stderr
        assert expected[changed] in result.stderr


@pytest.mark.parametrize(
    ("change", "filename"),
    [
        ("matching", "SKILL.md"),
        ("stale", "SKILL.md"),
        ("missing", "references/columns.md"),
        ("extra", "references/extra.md"),
    ],
)
def test_a_stale_skill_blocks_the_release(tmp_path: Path, change: str, filename: str) -> None:
    skill = tmp_path / "skills/openlinx"
    command = python_command(str(REPO_ROOT / "scripts/generate_skill.py"), str(skill))
    generated = subprocess.run(
        command.argv,
        env=command.env,
        cwd=tmp_path,
        capture_output=True,
        check=False,
        timeout=PROCESS_TIMEOUT,
    )
    assert generated.returncode == 0, generated.stderr
    path = skill / filename
    if change == "stale":
        original = path.read_bytes()
        assert original[:1] == b"-"
        path.write_bytes(b"!" + original[1:])
    elif change == "missing":
        path.unlink()
    elif change == "extra":
        path.write_bytes(b"Extra Skill file.\n")

    result = _release(tmp_path, "verify-skill")

    assert result.stdout == ""
    if change == "matching":
        assert (result.returncode, result.stderr) == (0, "")
    else:
        assert result.returncode == 1, result.stderr
        assert f"skills/openlinx/{filename}" in result.stderr
