"""Verify release selection through the scenario coverage command."""

import shutil
import subprocess
import sys
from pathlib import Path


def test_future_tasks_cannot_hide_a_current_scenario(tmp_path: Path) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    tool = scripts / "scenario_coverage.py"
    shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / tool.name, tool)
    change = tmp_path / "changes" / "example"
    spec = change / "specs" / "example" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        """\
### Requirement: Current behavior

> **v0.1**, except "An explicit exception", which is **v0.2**.

#### Scenario: An explicitly current scenario
- **THEN** it is required now

#### Scenario: A version quote in a scenario
> **v0.2.** An example from a separate specification.

#### Scenario: A sibling of the example
- **THEN** it is still required now

#### Scenario: An explicit exception
- **THEN** it is required later

### Requirement: Unversioned behavior
This requirement has no release annotation.

#### Scenario: A scenario named twice
- **THEN** it is required by the earliest task

#### Scenario: A scenario from a future task only
- **THEN** it is required later

#### Scenario: An already tested future scenario
- **THEN** its test is counted
""",
        encoding="utf-8",
    )
    (change / "tasks.md").write_text(
        """\
## 1. Current work
- [ ] 1.1 Drive "A scenario named twice".

## 2. Later work (v0.2)
- [ ] 2.1 Also verify "An explicitly current scenario".
- [ ] 2.2 Also verify "A scenario named twice".
- [ ] 2.3 Drive "A scenario from a future task only".
- [ ] 2.4 Drive "An already tested future scenario".
""",
        encoding="utf-8",
    )
    (tmp_path / "test_example.py").write_text(
        "def test_a_version_quote_in_a_scenario():\n"
        "    pass\n\n"
        "def test_an_already_tested_future_scenario():\n"
        "    pass\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(tool), str(spec)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert result.stdout.splitlines() == [
        "missing  2.1    An explicitly current scenario",
        "covered  -      A version quote in a scenario",
        "missing  -      A sibling of the example",
        "waiting  -      An explicit exception",
        "missing  1.1    A scenario named twice",
        "waiting  2.3    A scenario from a future task only",
        "covered  2.4    An already tested future scenario",
        "2 covered, 2 waiting, 3 missing, 0 twice",
    ]
