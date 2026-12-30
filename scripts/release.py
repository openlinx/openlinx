"""Verify release inputs before building or handing off the artifacts."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from email.parser import BytesParser
from fnmatch import fnmatchcase
from hashlib import file_digest
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _verify_version(tag: str) -> None:
    with Path("pyproject.toml").open("rb") as metadata:
        project = tomllib.load(metadata).get("project")
    version = project.get("version") if isinstance(project, dict) else None
    if not isinstance(version, str) or not version:
        raise ValueError("pyproject.toml must declare project.version")
    if tag != f"v{version}":
        raise ValueError(f"tag {tag!r} does not match project.version {version!r}")


def _object_sha(value: str) -> str:
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is None:
        raise argparse.ArgumentTypeError("expected a full Git object SHA")
    return value


def _git(
    git: str, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [git, "--no-replace-objects", *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _revision(git: str, revision: str) -> str | None:
    result = _git(git, "rev-parse", "--verify", "--end-of-options", revision)
    return result.stdout.strip() if result.returncode == 0 else None


def _event_commit(git: str, tag: str, event_sha: str) -> str:
    # A hex-looking branch name can resolve through Git's revision parser.
    object_revision = f"{event_sha}^{{object}}"
    oid = _revision(git, object_revision)
    if oid != event_sha and event_sha.strip("0"):
        _git(
            git,
            "fetch",
            "--no-tags",
            "--no-prune",
            "--no-write-fetch-head",
            "--refmap=",
            "origin",
            event_sha,
        )
        oid = _revision(git, object_revision)
    if oid == event_sha:
        commit = _revision(git, f"{event_sha}^{{commit}}")
        if commit is not None:
            return commit
    raise ValueError(f"tag {tag!r}: event object SHA {event_sha} does not resolve to a commit")


def _tag_target(git: str, tag: str, expected: str) -> str:
    ref = f"refs/tags/{tag}"
    peeled = f"{ref}^{{}}"
    result = _git(git, "ls-remote", "--quiet", "--tags", "--exit-code", "origin", ref, peeled)
    if result.returncode not in (0, 2):
        raise ValueError(f"cannot read tag {tag!r} from origin (expected source SHA {expected})")
    refs = {}
    for line in result.stdout.splitlines():
        oid, _, name = line.partition("\t")
        refs[name] = oid
    if ref not in refs:
        raise ValueError(f"tag {tag!r} is missing from origin (expected source SHA {expected})")
    return refs.get(peeled, refs[ref])


def _verify_source(tag: str, event_sha: str) -> str:
    _verify_version(tag)
    git = shutil.which("git")
    if git is None:
        raise ValueError("Git is required to verify the release checkout")
    expected = _event_commit(git, tag, event_sha)
    target = _tag_target(git, tag, expected)
    if target != expected:
        raise ValueError(
            f"tag {tag!r} expected source SHA {expected}, found origin tag target {target}"
        )
    checkout = _revision(git, "HEAD^{commit}")
    if checkout is None:
        raise ValueError(f"tag {tag!r} expected source SHA {expected}, checkout HEAD is unresolved")
    if checkout != expected:
        raise ValueError(f"tag {tag!r} expected source SHA {expected}, found checkout {checkout}")
    return expected


def _verify_record(
    record_path: Path, source_sha: str, *, original_record: bytes | None = None
) -> dict[str, object]:
    raw = record_path.read_bytes()
    record = json.loads(raw.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError(f"build record {record_path.name!r} must be a JSON object")
    recorded = record.get("source_sha")
    if recorded != source_sha:
        raise ValueError(
            f"build record {record_path.name!r} expected source SHA {source_sha}, "
            f"found {recorded!r}"
        )
    if original_record is not None and raw != original_record:
        raise ValueError(f"{record_path.name}: differs from the original build record")
    return record


def _distribution_names(version: str) -> tuple[str, str]:
    if re.fullmatch(r"[0-9][0-9a-z.!+]*", version) is None:
        raise ValueError(f"invalid release version {version!r}")
    return f"openlinx-{version}-py3-none-any.whl", f"openlinx-{version}.tar.gz"


def _release_files(version: str) -> dict[str, str]:
    """Map the stable job output prefixes to the files for this version."""
    wheel, sdist = _distribution_names(version)
    return {
        "wheel": wheel,
        "sdist": sdist,
        "install_sh": "install.sh",
        "install_ps1": "install.ps1",
        "checksums": "SHA256SUMS",
    }


def _check_metadata(path: Path, metadata: bytes, version: str) -> None:
    headers = BytesParser().parsebytes(metadata, headersonly=True)
    if headers.get_all("Name") != ["openlinx"] or headers.get_all("Version") != [version]:
        raise ValueError(f"{path.name}: package metadata must identify openlinx {version}")


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def _checksums(payloads: dict[str, str]) -> bytes:
    lines = (f"{digest}  {name}\n" for name, digest in sorted(payloads.items()))
    return "".join(lines).encode("utf-8")


def _artifact_digests(bundle: Path, version: str) -> dict[str, str]:
    wheel_name, sdist_name = _distribution_names(version)
    if {path.name for path in bundle.iterdir()} != {wheel_name, sdist_name}:
        raise ValueError(f"build must produce exactly {wheel_name} and {sdist_name}")
    wheel, sdist = bundle / wheel_name, bundle / sdist_name
    try:
        with zipfile.ZipFile(wheel) as archive:
            wheel_metadata = archive.read(f"openlinx-{version}.dist-info/METADATA")
        with tarfile.open(sdist, mode="r:gz") as archive:
            metadata = archive.extractfile(f"openlinx-{version}/PKG-INFO")
            if metadata is None:
                raise ValueError(f"{sdist.name}: PKG-INFO must be a file")
            with metadata:
                sdist_metadata = metadata.read()
    except (KeyError, tarfile.TarError, zipfile.BadZipFile) as error:
        raise ValueError(
            f"cannot read metadata from {wheel.name} and {sdist.name}: {error}"
        ) from error
    _check_metadata(wheel, wheel_metadata, version)
    _check_metadata(sdist, sdist_metadata, version)
    return {wheel.name: _sha256(wheel), sdist.name: _sha256(sdist)}


def _require_output(result: subprocess.CompletedProcess[str], operation: str) -> str:
    if result.returncode != 0:
        raise ValueError(f"{operation} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _skill_files(root: Path) -> set[Path]:
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError(f"expected a Skill directory at {root.as_posix()}")
    return {
        path.relative_to(root) for path in root.rglob("*") if path.is_symlink() or not path.is_dir()
    }


def _verify_skill() -> None:
    committed = Path("skills/openlinx")
    generator = Path(__file__).resolve().with_name("generate_skill.py")
    with tempfile.TemporaryDirectory(prefix="release-skill-") as temp:
        generated = Path(temp) / committed.name
        _require_output(
            subprocess.run(
                [sys.executable, str(generator), str(generated)],
                capture_output=True,
                encoding="utf-8",
                check=False,
                timeout=30,
            ),
            "regenerate Skill",
        )
        expected = _skill_files(generated)
        entry = generated / "SKILL.md"
        if entry.is_symlink() or not entry.is_file():
            raise ValueError(f"Skill generator did not write {(committed / entry.name).as_posix()}")
        actual = _skill_files(committed)
        changed = set()
        for name in expected & actual:
            path = committed / name
            if (
                path.is_symlink()
                or not path.is_file()
                or path.read_bytes() != (generated / name).read_bytes()
            ):
                changed.add(name)
        differences = [
            f"{kind} {(committed / name).as_posix()}"
            for kind, paths in (
                ("missing", expected - actual),
                ("unexpected", actual - expected),
                ("different", changed),
            )
            for name in sorted(paths)
        ]
        if differences:
            raise ValueError("stale Skill: " + ", ".join(differences))


def _build_archive(git: str, source: str, scratch: Path) -> Path:
    objects = _require_output(
        _git(git, "rev-parse", "--path-format=absolute", "--git-path", "objects"),
        "locate Git objects",
    )
    bare = scratch / "archive.git"
    # Git archive consults local attributes, even for an explicit commit.
    # Borrow the immutable objects in a separate repository with no local attributes.
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1")
    object_format = "sha256" if len(source) == 64 else "sha1"
    _require_output(
        _git(
            git,
            "init",
            "--bare",
            "--template=",
            f"--object-format={object_format}",
            str(bare),
            env=environment,
        ),
        "initialize archive repository",
    )
    alternates = bare / "objects" / "info" / "alternates"
    # Git removes the LF delimiter and treats any preceding CR as part of the path.
    alternates.write_text(Path(objects).as_posix() + "\n", encoding="utf-8", newline="\n")
    source_tar = scratch / "source.tar"
    _require_output(
        _git(
            git,
            f"--git-dir={bare}",
            "-c",
            f"core.attributesFile={os.devnull}",
            "archive",
            f"--output={source_tar}",
            source,
            env=environment,
        ),
        "git archive",
    )
    checkout = scratch / "checkout"
    checkout.mkdir()
    # Archive the verified commit so changes and ignored files in the caller's tree stay out.
    with tarfile.open(source_tar, mode="r:") as archive:
        archive.extractall(checkout, filter="data")
    return checkout


def _verify_default_install(name: str, version: str, lines: list[str]) -> None:
    # The smoke runs supply a wheel, so they never execute the default PyPI command.
    # Check that command and the PowerShell assignment together in the archived scripts.
    if name == "install.sh":
        prefix = '"$uv" tool install '
        expected = [prefix + '--python "$PYTHON_VERSION" "openlinx==$OPENLINX_VERSION" ||']
    else:
        prefix = "& $uv tool install "
        expected = [
            "$expected = $OpenLinxVersion",
            prefix + '--python $PythonVersion "openlinx==$expected"',
        ]
    defaults = [
        lines[end - len(expected) : end]
        for end, line in enumerate(lines, start=1)
        if line.startswith(prefix) and " --reinstall " not in line
    ]
    if defaults != [expected]:
        raise ValueError(f"{name}: expected default openlinx=={version}, found {defaults!r}")


def _verify_installer_versions(checkout: Path, version: str) -> None:
    scripts = checkout / "scripts"
    # Check the literal defaults in the archive without executing either installer.
    for name, assignment, expected in (
        ("install.sh", r"^[ \t]*OPENLINX_VERSION=(.*)$", version),
        ("install.ps1", r"(?i)^[ \t]*\$OpenLinxVersion[ \t]*=[ \t]*(.*)$", f"'{version}'"),
    ):
        path = scripts / name
        if scripts.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError(f"{name}: expected a regular installer file")
        source = path.read_text(encoding="utf-8")
        pins = re.findall(assignment, source, re.MULTILINE)
        if pins != [expected]:
            raise ValueError(f"{name}: expected one version pin for {version}, found {pins!r}")
        lines = [line.strip() for line in source.splitlines() if line.strip()]
        lines = [line for line in lines if not line.startswith("#")]
        _verify_default_install(name, version, lines)
        # Also reject conflicting literals in other paths such as the dry run.
        code = "\n".join(lines)
        requirement = r"(?i)\bopenlinx[ \t]*==[ \t]*"
        literal = r"([vV]?[0-9][a-zA-Z0-9.!+_-]*)"
        selected = re.findall(requirement + literal, code)
        for variable in re.findall(requirement + r"\$\{?(\w+)", code):
            target = rf"(?i:\${variable})" if name == "install.ps1" else variable
            binding = rf"""^[ \t]*{target}[ \t]*=[ \t]*['"]?"""
            selected.extend(re.findall(binding + literal, code, re.MULTILINE))
        for pin in selected:
            if pin != version:
                raise ValueError(f"{name}: expected openlinx=={version}, found openlinx=={pin}")


def _verify_build_backend(checkout: Path, requested_version: str) -> str:
    requirement = f"uv_build=={requested_version}"
    with (checkout / "pyproject.toml").open("rb") as metadata:
        build_system = tomllib.load(metadata).get("build-system", {})
    if build_system.get("build-backend") != "uv_build" or build_system.get("requires") != [
        requirement
    ]:
        raise ValueError(
            f"expected the verified commit to declare {requirement}, "
            f"found build-system {build_system!r}"
        )
    try:
        version = installed_version("uv-build")
    except PackageNotFoundError as error:
        raise ValueError(f"{requirement} is missing; run uv sync --locked") from error
    if version != requested_version:
        raise ValueError(f"expected {requirement}, found uv_build=={version}; run uv sync --locked")
    return requirement


def _build_release(tag: str, event_sha: str, backend_version: str, output: Path) -> str:
    source = _verify_source(tag, event_sha)
    git, uv = shutil.which("git"), shutil.which("uv")
    if git is None or uv is None:
        raise ValueError("Git and uv are required to build a release")
    if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", backend_version) is None:
        raise ValueError("specify an exact uv_build version such as 0.13.4")
    uv_version = _require_output(
        subprocess.run([uv, "--version"], capture_output=True, text=True, check=False, timeout=10),
        "uv --version",
    )
    timestamp = int(
        _require_output(_git(git, "show", "-s", "--format=%ct", source), "git show timestamp")
    )
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError(f"release output directory already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".release-", dir=output.parent) as temp:
        scratch = Path(temp)
        checkout = _build_archive(git, source, scratch)
        version = tag[1:]
        _verify_installer_versions(checkout, version)
        backend = _verify_build_backend(checkout, backend_version)
        bundle = scratch / "bundle"
        # Use the backend from the locked environment, including when uv embeds the same version.
        # Discard uv settings such as UV_WORKING_DIR that can redirect the build elsewhere.
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("UV_") and key not in {"PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"}
        }
        environment["SOURCE_DATE_EPOCH"] = str(timestamp)
        _require_output(
            subprocess.run(
                [
                    uv,
                    "--no-config",
                    "--offline",
                    "--no-cache",
                    "build",
                    "--force-pep517",
                    "--no-build-isolation",
                    "--no-create-gitignore",
                    "--no-python-downloads",
                    "--python",
                    sys.executable,
                    "--out-dir",
                    str(bundle),
                ],
                cwd=checkout,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
                timeout=90,
            ),
            "uv build",
        )
        digests = _artifact_digests(bundle, version)
        for name in ("install.sh", "install.ps1"):
            script = shutil.copyfile(checkout / "scripts" / name, bundle / name)
            digests[name] = _sha256(script)
        checksums = bundle / "SHA256SUMS"
        checksums.write_bytes(_checksums(digests))
        digests[checksums.name] = _sha256(checksums)
        if _verify_source(tag, event_sha) != source:
            raise ValueError(f"tag {tag!r}: source changed during build")
        record = json.dumps(
            {
                "source_sha": source,
                "inputs": {
                    "build_backend": backend,
                    "platform": platform.platform(),
                    "python": platform.python_version(),
                    "source_date_epoch": timestamp,
                    "uv": uv_version,
                },
                "sha256": digests,
            },
            indent=2,
            sort_keys=True,
        )
        (bundle / "build.json").write_text(record + "\n", encoding="utf-8", newline="\n")
        bundle.rename(output)
    return record


def _digest_argument(value: str) -> str:
    if _SHA256.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("expected a SHA-256 digest")
    return value


def _verify_bundle(
    record_path: Path,
    *,
    source_sha: str,
    build_source_sha: str,
    digests: dict[str, str],
    original_record: bytes | None = None,
) -> None:
    if build_source_sha != source_sha or not source_sha.strip("0"):
        raise ValueError(f"build output expected source SHA {source_sha}, found {build_source_sha}")
    if record_path.name != "build.json":
        raise ValueError("the release record must be named build.json")
    if record_path.parent.is_symlink():
        raise ValueError("release bundle must be a regular directory")
    paths = {path.name: path for path in record_path.parent.iterdir()}
    unexpected = paths.keys() - {record_path.name, *digests}
    if unexpected:
        raise ValueError(f"unexpected files in release bundle: {', '.join(sorted(unexpected))}")
    for path in (record_path, *(record_path.parent / name for name in digests)):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{path.name}: release bundle must contain a regular file")
    record = _verify_record(record_path, source_sha, original_record=original_record)
    recorded = record.get("sha256")
    if not isinstance(recorded, dict) or recorded.keys() != digests.keys():
        raise ValueError(f"build record must name exactly {', '.join(digests)}")
    for name, expected in digests.items():
        if recorded[name] != expected:
            raise ValueError(
                f"{name}: build record SHA-256 {recorded[name]!r} "
                f"differs from build output {expected}"
            )
        actual = _sha256(record_path.parent / name)
        if actual != expected:
            raise ValueError(
                f"{name}: expected build output SHA-256 {expected}, found file {actual}"
            )
    payloads = {name: digest for name, digest in digests.items() if name != "SHA256SUMS"}
    if (record_path.parent / "SHA256SUMS").read_bytes() != _checksums(payloads):
        raise ValueError("SHA256SUMS must list the four payloads in filename order with LF endings")


def _verify_handoff(
    tag: str, event_sha: str, record_path: Path, original_record: bytes, outputs: Path
) -> None:
    """Write Actions outputs only for the verified checkout and the first build's bytes."""
    source = _verify_source(tag, event_sha)
    files = _release_files(tag[1:])

    manifest = json.loads(original_record.decode("utf-8"))
    recorded = manifest.get("sha256") if isinstance(manifest, dict) else None
    if not isinstance(recorded, dict) or recorded.keys() != set(files.values()):
        raise ValueError(f"build record must name exactly {', '.join(files.values())}")
    digests = {}
    for name in files.values():
        digest = recorded[name]
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise ValueError(f"{name}: build record must have a SHA-256 digest")
        digests[name] = digest

    _verify_bundle(
        record_path,
        source_sha=source,
        build_source_sha=source,
        digests=digests,
        original_record=original_record,
    )
    with outputs.open("a", encoding="utf-8", newline="\n") as file:
        file.write(f"source_sha={source}\n")
        for key, name in files.items():
            file.write(f"{key}_sha256={digests[name]}\n")


@dataclass(frozen=True, kw_only=True)
class Publication:
    tag: str
    event_sha: str
    build_source_sha: str
    record: Path
    digests: dict[str, str]


def _verify_publication(bundle: Publication) -> None:
    source = _verify_source(bundle.tag, bundle.event_sha)
    _verify_bundle(
        bundle.record,
        source_sha=source,
        build_source_sha=bundle.build_source_sha,
        digests=bundle.digests,
    )


def _github_command(*arguments: str) -> str:
    gh = shutil.which("gh")
    if gh is None:
        raise ValueError("GitHub CLI is required to publish release assets")
    return _require_output(
        subprocess.run(
            [gh, *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=90,
        ),
        "gh " + " ".join(arguments[:2]),
    )


def _github_list(endpoint: str, github: Callable[..., str]) -> list[dict[str, object]]:
    pages = json.loads(github("api", "--hostname", "github.com", "--paginate", "--slurp", endpoint))
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError(f"GitHub did not return a paginated list for {endpoint}")
    if any(not isinstance(item, dict) for page in pages for item in page):
        raise ValueError(f"GitHub returned an invalid object for {endpoint}")
    return [item for page in pages for item in page]


def _ruleset_applies(rule: dict[str, object], tag: str) -> bool:
    conditions = rule.get("conditions")
    refs = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if not isinstance(refs, dict):
        return False
    includes, excludes = refs.get("include"), refs.get("exclude")
    if not isinstance(includes, list) or not isinstance(excludes, list):
        return False

    if not all(
        isinstance(pattern, str)
        and (pattern == "~ALL" or re.fullmatch(r"refs/tags/[A-Za-z0-9._+!*/?-]+", pattern))
        for pattern in (*includes, *excludes)
    ):
        return False

    def covers(pattern: str) -> bool:
        if pattern == "~ALL":
            return True
        suffix = pattern.removeprefix("refs/tags/")
        # With FNM_PATHNAME, each leading **/ can consume zero path components.
        while suffix.startswith("**/"):
            suffix = suffix.removeprefix("**/")
        return "/" not in suffix and fnmatchcase(tag, suffix)

    return any(map(covers, includes)) and not any(map(covers, excludes))


def verify_tag_rules(repository: str, tag: str, github: Callable[..., str]) -> None:
    """Require active update and deletion rules covering the exact release ref."""
    if re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repository) is None:
        raise ValueError(f"invalid GitHub repository {repository!r}")
    endpoint = f"repos/{repository}/rulesets"
    for summary in _github_list(f"{endpoint}?per_page=100", github):
        rule_id = summary.get("id")
        if (
            summary.get("target") != "tag"
            or summary.get("enforcement") != "active"
            or type(rule_id) is not int
        ):
            continue
        rule = json.loads(github("api", "--hostname", "github.com", f"{endpoint}/{rule_id}"))
        if (
            not isinstance(rule, dict)
            or rule.get("target") != "tag"
            or rule.get("enforcement") != "active"
            or not _ruleset_applies(rule, tag)
        ):
            continue
        rules = rule.get("rules")
        kinds = (
            {entry.get("type") for entry in rules if isinstance(entry, dict)}
            if isinstance(rules, list)
            else set()
        )
        # GitHub hides the bypass list from read-only tokens. Maintainers check it
        # at release approval, and a visible bypass always rules this ruleset out.
        if {"update", "deletion"} <= kinds and rule.get("bypass_actors", []) == []:
            return
    raise ValueError(f"tag {tag!r} requires an active ruleset restricting updates and deletion")


def _is_prerelease(tag: str) -> bool:
    # A local version label does not affect the public version's release phase.
    return re.search(r"(?:a|b|rc|\.dev)[0-9]+", tag.partition("+")[0]) is not None


def _github_release(
    repository: str, tag: str, github: Callable[..., str]
) -> dict[str, object] | None:
    records = _github_list(f"repos/{repository}/releases?per_page=100", github)
    # GitHub uses target_commitish to create a missing tag. The verified ref
    # identifies the commit for existing tags, even when this field says main.
    matches = [item for item in records if item.get("tag_name") == tag]
    if len(matches) > 1:
        raise ValueError(f"GitHub has multiple releases for {tag}")
    if not matches:
        return None
    release = matches[0]
    expected = _is_prerelease(tag)
    actual = release.get("prerelease")
    if actual is not expected:
        raise ValueError(f"GitHub release {tag!r} has prerelease={actual!r}, expected {expected}")
    return release


def _github_assets(release: dict[str, object], bundle: Publication) -> set[str]:
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError(f"GitHub release {bundle.tag!r} did not return its assets")
    found: set[str] = set()
    for asset in assets:
        name = asset.get("name") if isinstance(asset, dict) else None
        if not isinstance(name, str) or name in found or name not in bundle.digests:
            raise ValueError(f"GitHub release {bundle.tag!r} has an unexpected asset {name!r}")
        if (
            release.get("draft") is True
            and asset.get("state") == "starter"
            and type(asset.get("size")) is int
            and asset["size"] == 0
            and asset.get("digest") in (None, "")
            and type(asset.get("id")) is int
            and asset["id"] > 0
        ):
            raise ValueError(
                f"GitHub draft {bundle.tag!r} has empty starter asset {name!r} (ID {asset['id']}). "
                "Confirm it is still empty on this draft, remove only that asset and rerun "
                "the failed GitHub job."
            )
        if (
            asset.get("state") != "uploaded"
            or asset.get("digest") != f"sha256:{bundle.digests[name]}"
        ):
            raise ValueError(f"GitHub release {bundle.tag!r} asset {name!r} differs from the build")
        found.add(name)
    return found


def publish_github(bundle: Publication, repository: str, github: Callable[..., str]) -> None:
    """Verify before each GitHub write and continue a partially uploaded matching draft."""

    def verify_before_write() -> None:
        verify_tag_rules(repository, bundle.tag, github)
        _verify_publication(bundle)

    verify_before_write()
    repo = ("--repo", f"github.com/{repository}")
    release = _github_release(repository, bundle.tag, github)
    if release is None:
        verify_before_write()
        prerelease = ["--prerelease"] if _is_prerelease(bundle.tag) else []
        github(
            "release",
            "create",
            bundle.tag,
            "--verify-tag",
            "--draft",
            "--generate-notes",
            *prerelease,
            *repo,
        )
        release = _github_release(repository, bundle.tag, github)
        if release is None:
            raise ValueError(f"GitHub did not return the draft for {bundle.tag!r}")

    existing = _github_assets(release, bundle)
    if release.get("draft") is False and existing == bundle.digests.keys():
        verify_before_write()
        return
    if release.get("draft") is not True:
        raise ValueError(f"expected a draft GitHub release for {bundle.tag!r}")

    for asset in (name for name in bundle.digests if name not in existing):
        path = bundle.record.parent / asset
        verify_before_write()
        github("release", "upload", bundle.tag, str(path.absolute()), *repo)

    updated = _github_release(repository, bundle.tag, github)
    if (
        updated is None
        or updated.get("draft") is not True
        or _github_assets(updated, bundle) != bundle.digests.keys()
    ):
        raise ValueError(f"GitHub draft {bundle.tag!r} is missing checked assets")
    verify_before_write()
    github("release", "edit", bundle.tag, "--draft=false", *repo)


def _stage_pypi(
    record: Path, output: Path, digests: dict[str, str], tag: str, event_sha: str
) -> None:
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError(f"publication directory already exists: {output}")
    with tempfile.TemporaryDirectory(prefix=".release-pypi-", dir=output.parent) as temp:
        staged = Path(temp) / "dist"
        staged.mkdir()
        for name in _distribution_names(tag[1:]):
            expected = digests[name]
            copy = staged / name
            shutil.copyfile(record.parent / name, copy)
            if _sha256(copy) != expected:
                raise ValueError(f"{name}: staged file differs from build output {expected}")
        # The handoff to the PyPI action happens only after re-reading the ref.
        _verify_source(tag, event_sha)
        staged.rename(output)


def _bundle_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--tag", required=True, help="release tag, including its v prefix")
    command.add_argument(
        "--build-source-sha", required=True, type=_object_sha, help="build output SHA"
    )
    command.add_argument("--record", required=True, type=Path, help="downloaded build record")
    for asset in ("wheel", "sdist", "install-sh", "install-ps1", "checksums"):
        command.add_argument(
            f"--{asset}-sha256", required=True, type=_digest_argument, help="build output"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    source = commands.add_parser(
        "verify-source", help="verify the checkout and origin tag from the repository root"
    )
    source.add_argument("--tag", required=True, help="release tag, including its v prefix")
    source.add_argument(
        "--event-sha", required=True, type=_object_sha, help="push event object SHA"
    )
    source.add_argument("--event-deleted", action="store_true", help="the event deleted the tag")
    commands.add_parser("verify-skill", help="compare the committed Skill with a fresh generation")
    record = commands.add_parser("verify-record", help="verify a build record's source commit")
    record.add_argument("--record", required=True, type=Path, help="path to the build record")
    record.add_argument("--source-sha", required=True, type=_object_sha, help="verified source SHA")
    build = commands.add_parser(
        "build",
        help="build distributions, installers, checksums and a record after uv sync --locked",
    )
    build.add_argument("--tag", required=True, help="release tag, including its v prefix")
    build.add_argument("--event-sha", required=True, type=_object_sha, help="push event object SHA")
    build.add_argument("--backend-version", required=True, help="exact uv_build version")
    build.add_argument("--out-dir", required=True, type=Path, help="new bundle directory")
    handoff = commands.add_parser(
        "verify-handoff", help="verify the built files against the original record on stdin"
    )
    handoff.add_argument("--tag", required=True, help="release tag, including its v prefix")
    handoff.add_argument(
        "--event-sha", required=True, type=_object_sha, help="push event object SHA"
    )
    handoff.add_argument("--record", required=True, type=Path, help="build record in the bundle")
    handoff.add_argument("--github-output", required=True, type=Path, help="Actions output file")
    bundle = commands.add_parser(
        "verify-bundle", help="verify downloaded files against build outputs"
    )
    _bundle_arguments(bundle)
    bundle.add_argument(
        "--source-sha", required=True, type=_object_sha, help="verified push commit"
    )
    publication = commands.add_parser(
        "verify-publication", help="verify the current tag and downloaded bundle before a write"
    )
    _bundle_arguments(publication)
    publication.add_argument(
        "--event-sha", required=True, type=_object_sha, help="push event object SHA"
    )
    publication.add_argument("--out-dir", type=Path, help="stage only the PyPI distributions here")
    publication.add_argument("--repository", help="check the GitHub ruleset for owner/repository")
    github = commands.add_parser(
        "publish-github", help="publish a GitHub release with the verified files"
    )
    _bundle_arguments(github)
    github.add_argument("--event-sha", required=True, type=_object_sha)
    github.add_argument("--repository", required=True, help="GitHub owner/repository")
    args = parser.parse_args()
    try:
        if args.command == "verify-source":
            if args.event_deleted:
                raise ValueError(f"tag {args.tag!r}: a deletion event cannot release a tag")
            print(_verify_source(args.tag, args.event_sha))
        elif args.command == "verify-skill":
            _verify_skill()
        elif args.command == "build":
            print(_build_release(args.tag, args.event_sha, args.backend_version, args.out_dir))
        elif args.command == "verify-handoff":
            _verify_handoff(
                args.tag, args.event_sha, args.record, sys.stdin.buffer.read(), args.github_output
            )
        elif args.command in {"verify-bundle", "verify-publication", "publish-github"}:
            if not args.tag.startswith("v"):
                raise ValueError("release tag must have a v prefix")
            digests = {
                name: vars(args)[f"{key}_sha256"]
                for key, name in _release_files(args.tag[1:]).items()
            }
            if args.command == "verify-bundle":
                _verify_bundle(
                    args.record,
                    source_sha=args.source_sha,
                    build_source_sha=args.build_source_sha,
                    digests=digests,
                )
            else:
                release_bundle = Publication(
                    tag=args.tag,
                    event_sha=args.event_sha,
                    build_source_sha=args.build_source_sha,
                    record=args.record,
                    digests=digests,
                )
                if args.command == "publish-github":
                    publish_github(release_bundle, args.repository, _github_command)
                else:
                    if args.repository is not None:
                        verify_tag_rules(args.repository, args.tag, _github_command)
                    _verify_publication(release_bundle)
                    if args.out_dir is not None:
                        _stage_pypi(args.record, args.out_dir, digests, args.tag, args.event_sha)
        else:
            _verify_record(args.record, args.source_sha)
    except (OSError, ValueError, subprocess.TimeoutExpired, tarfile.TarError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
