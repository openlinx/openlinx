"""Checks that every scenario of a spec has exactly one test named after it (docs/testing.md).

A check that is run, never a test, since a scenario of a later version has no test yet:

    uv run python scripts/scenario_coverage.py openspec/changes/<change>/specs/<capability>/spec.md

A scenario's test is `test_` and its title in snake case, so "A cookie value is not stored" is
`test_a_cookie_value_is_not_stored`. Omit a trailing platform tag such as (Windows) unless
scenarios differ by that tag alone. Tests are the ids of `pytest --collect-only`. A scenario
without a test is waiting when its release is beyond `--release` (default 0.1). The opening version
can name exceptions in quotes with their own version. For unversioned requirements, use the
earliest task group that names the scenario. It prints each scenario as
`covered`, `waiting`, `missing` or `twice`, with the task of tasks.md that names it in quotes,
or `-`; a missing one also gets any test whose name is close to it, as a renamed scenario leaves
behind. Then a count of each. It exits 1 when a scenario is missing or has more than one test.
"""

import argparse
import difflib
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

SCENARIO = re.compile(r"^#### Scenario: (.+?)\s*$")
REQUIREMENT = re.compile(r"^### Requirement: ")
VERSION = r"(\d+\.\d+(?:\.\d+)?)"
REQUIREMENT_VERSION = re.compile(r"^(?:> )?\*\*\(?v" + VERSION + r"(?:\)|\.)?\*\*")
EXCEPTION_VERSION = re.compile(r"\*\*v" + VERSION + r"\.?\*\*")
GROUP_VERSION = re.compile(r"^## .*\(v" + VERSION + r"\)")
TASK_GROUP = re.compile(r"^## ")
TASK = re.compile(r"^- \[[ x]\] (\d+\.\d+[a-z]?) ")
QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”')
# The title already says where a platform's scenario runs, as in "... on Windows (Windows)".
PLATFORM_TAG = re.compile(r"\s*\((?:Windows|POSIX|macOS|macOS and Linux)\)$")
CLOSE = 0.8
FIRST_RELEASE = (0, 1, 0)


@dataclass(frozen=True)
class Scenario:
    title: str
    release: tuple[int, ...] | None


def snake_case(title: str) -> str:
    # Every run of other characters is one _, an apostrophe too: "image's" is image_s.
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")


def release_version(value: str) -> tuple[int, int, int]:
    if not re.fullmatch(VERSION, value):
        raise argparse.ArgumentTypeError("a release is written as X.Y or X.Y.Z")
    major, minor, *patch = (int(part) for part in value.split("."))
    return major, minor, patch[0] if patch else 0


def _quoted_titles(text: str) -> list[str]:
    return [match[1] or match[2] for match in QUOTED.finditer(text)]


def scenarios(spec: Path) -> list[Scenario]:
    found: list[Scenario] = []
    release = None
    exceptions: dict[str, tuple[int, ...]] = {}
    expecting_body = False
    for line in spec.read_text(encoding="utf-8").splitlines():
        if REQUIREMENT.match(line):
            release, expecting_body = None, True
            exceptions = {}
            continue
        if expecting_body and line.strip():
            expecting_body = False
            if match := REQUIREMENT_VERSION.match(line):
                release = release_version(match.group(1))
                rest = line[match.end() :]
                if rest.startswith(", except ") and (exception := EXCEPTION_VERSION.search(rest)):
                    titles = _quoted_titles(rest[: exception.start()])
                    exceptions = dict.fromkeys(titles, release_version(exception.group(1)))
        if match := SCENARIO.match(line):
            title = match.group(1)
            found.append(Scenario(title, exceptions.get(title, release)))
    return found


def scenario_names(found: list[Scenario]) -> dict[str, str]:
    slugs = {scenario.title: snake_case(PLATFORM_TAG.sub("", scenario.title)) for scenario in found}
    repeated = Counter(slugs.values())
    return {
        title: "test_" + (snake_case(title) if repeated[slug] > 1 else slug)
        for title, slug in slugs.items()
    }


@dataclass(frozen=True)
class Tasks:
    # The first task that names each title in quotes.
    task_of: dict[str, str]
    # The earliest release whose tasks name the title.
    releases: dict[str, tuple[int, ...]]


def tasks_of(spec: Path) -> Tasks:
    # openspec/changes/<change>/specs/<capability>/spec.md
    tasks = spec.parents[2] / "tasks.md"
    found = Tasks({}, {})
    if not tasks.is_file():
        return found
    release, task = FIRST_RELEASE, None
    body: list[str] = []
    for line in [*tasks.read_text(encoding="utf-8").splitlines(), ""]:
        if task is not None:
            if line.startswith(" "):
                body.append(line.strip())
                continue
            # A quoted title can span the task's indented continuation lines.
            for title in _quoted_titles(" ".join(body)):
                found.task_of.setdefault(title, task)
                found.releases[title] = min(release, found.releases.get(title, release))
            task = None
        if TASK_GROUP.match(line):
            match_version = GROUP_VERSION.match(line)
            release = release_version(match_version.group(1)) if match_version else FIRST_RELEASE
        elif match := TASK.match(line):
            task = match.group(1)
            body = [line[match.end() :]]
    return found


def test_names(root: Path) -> list[str]:
    """Each test function once per module, parametrised ones too."""
    command = [sys.executable, "-m", "pytest", "--collect-only", "-q", "--no-cov"]
    collected = subprocess.run(
        [*command, "-p", "no:cacheprovider"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    ids = {line.split("[")[0] for line in collected.splitlines() if "::" in line}
    return [test_id.rsplit("::", 1)[1] for test_id in sorted(ids)]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("spec", type=Path, help="a spec.md with #### Scenario: headings")
    parser.add_argument("--release", default=FIRST_RELEASE, type=release_version)
    args = parser.parse_args(argv)
    spec = args.spec.resolve()
    root = Path(__file__).resolve().parents[1]
    tasks = tasks_of(spec)
    names = test_names(root)
    counts = Counter(names)
    totals: Counter[str] = Counter()
    found = scenarios(spec)
    scenario_tests = scenario_names(found)
    for scenario in found:
        test_name = scenario_tests[scenario.title]
        count = counts[test_name]
        release = scenario.release or tasks.releases.get(scenario.title)
        if count == 1:
            state = "covered"
        elif count > 1:
            state = "twice"
        elif release is not None and release > args.release:
            state = "waiting"
        else:
            state = "missing"
        totals[state] += 1
        line = f"{state:<8} {tasks.task_of.get(scenario.title, '-'):<6} {scenario.title}"
        if state == "missing":
            close = difflib.get_close_matches(test_name, names, n=3, cutoff=CLOSE)
            line += f"  (close: {', '.join(close)})" if close else ""
        print(line)
    states = ("covered", "waiting", "missing", "twice")
    print(", ".join(f"{totals[state]} {state}" for state in states))
    return 1 if totals["missing"] or totals["twice"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
