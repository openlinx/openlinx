> [Revisit the bundle](../../../../../ROADMAP.md#priorities-after-rc1) when
> a specific client needs the local MCP server.

## ADDED Requirements

### Requirement: MCP bundle in the release

Starting with the first release that includes the MCP server, the release
workflow of `085-add-release` SHALL build and verify the MCP bundle with the
other assets, cover it in `SHA256SUMS` and attach it to the GitHub release.
Only the wheel and sdist go to PyPI. The existing checks and publication
order of 085 SHALL still apply.

#### Scenario: Bundle built in the release
- **WHEN** the workflow is parsed
- **THEN** a step of the `build` job runs `scripts/build_mcpb.py`, before the step that writes `SHA256SUMS`

#### Scenario: Bundle is a release asset
- **WHEN** the workflow is parsed
- **THEN** the `github-release` job uploads `openlinx-<version>.mcpb` together with the wheel, the sdist, both scripts and `SHA256SUMS`

## MODIFIED Requirements

### Requirement: Supported Python range

**In short:** The selected interpreter must be within the package's tested range.

The package SHALL declare `requires-python = ">=3.12,<3.15"` and classifiers
for Python 3.12, 3.13 and 3.14. Both scripts SHALL pass the Python line
from `.python-version`, currently `3.14`. The file
`packaging/mcpb/.python-version` SHALL select the same line. The guide SHALL explain the pin
using the supported range and the interpreter exercised in release checks.

#### Scenario: Pins agree
- **WHEN** `requires-python` from `pyproject.toml` and the Python versions declared by both installers and the bundle are read
- **THEN** `requires-python` is `>=3.12,<3.15`, both scripts and the bundle say `3.14`, and `3.14` satisfies `requires-python`

#### Scenario: Wheel metadata
- **WHEN** the `Requires-Python` field in the `METADATA` of the wheel built by `uv build` is parsed as a specifier set
- **THEN** it equals the specifier set `>=3.12,<3.15`

#### Scenario: Pin explained
- **WHEN** `docs/installation.md` is read
- **THEN** it names Python 3.14 as the release check interpreter within `>=3.12,<3.15`
