# Changelog

## 0.1.0rc1

Published on 29 December 2026 on [PyPI](https://pypi.org/project/openlinx/0.1.0rc1/)
and [GitHub](https://github.com/openlinx/openlinx/releases/tag/v0.1.0rc1).

This first public pre-release includes changes since
the [6 December source baseline](https://github.com/openlinx/openlinx/tree/c0162dc3).

### Added

- New [Crawl files](docs/crawl-store.md#crawl-files) use a host label by
  default. Choose a filename label with `--crawl-name` and group Crawls
  with [`--workspace-name`](docs/workspace.md#named-workspaces). Existing
  files stay readable in place.
- Run `linx` in a terminal for a [one-screen guide](docs/cli.md#find-a-command).
  Full help remains available through pipes and files. Both installers now
  suggest a [first Crawl](docs/installation.md#after-installation) after success.
- [Install from a local wheel](docs/installation.md#install-from-a-local-bundle)
  on Linux, macOS and Windows. Preview the changes with `--dry-run` in sh
  or `-DryRun` in PowerShell. Both installers check the installed CLI
  with Doctor and use [`--require-missing`](docs/skill.md#protect-an-existing-skill)
  to preserve a Skill that appears while the CLI starts.
- Start a [background Crawl](docs/crawl-control.md#run-a-crawl-in-the-background)
  with `--detach`. Inspect progress, request a graceful stop and resume
  unfinished work in the same Crawl file.
- Filter and sort a Rule's [Affected URLs](docs/cli.md#listing-issues).
  Use `--fields` to keep the result small.
- Check installation and Workspace problems with [Doctor](docs/doctor.md).
  The [Skill](docs/skill.md) teaches Codex and Claude Code how to run a
  bounded Quick check and report the evidence.

### Changed

- Global Crawls use a Workspace named after the Seed host. Its settings
  file, when present, replaces the global file in full. Check
  [which settings apply](docs/workspace.md#which-settings-file-applies)
  and [refresh an archive Skill](docs/skill.md#how-the-agent-checks-the-cli)
  before relying on a configured URL limit.
- Page preparation runs in a process pool by default. The
  [benchmark record](docs/benchmarks.md) distinguishes HTTP Crawls from
  Writer-only measurements.
- New Crawl files use a `WITHOUT ROWID` Links table and a composite target
  and type index. See [Store compatibility](docs/crawl-store.md) before
  continuing an older Crawl.
- The [release workflow](docs/releasing.md) checks tag and source identity,
  compares builds and tests one wheel on Linux, macOS and Windows before
  publication.

### Fixed

- A path alias can no longer bypass a link check inside a
  [named Workspace](docs/workspace.md#named-workspaces). `linx init`
  checks each link before writing settings, including aliases on a
  case-insensitive volume.
- IPv4-mapped IPv6 Seeds now produce a valid [Crawl filename](docs/crawl-store.md#crawl-files).
- Resume now waits up to five seconds to read the Crawl state if SQLite
  is busy. Stop polls keep their own deadline.
- A competing `resume --detach` reports `crawl_locked` even if the other
  writer acquires its claim after validation. A late start confirmation
  returns `detach_unconfirmed`. Use `linx status` before retrying.
- Page and Issue cursors reject a different crawl file with the same Crawl ID.
- A charset example inside a script no longer changes the Page title or the
  encoding of a Link's query string. A self-closing SVG element no longer
  hides a later HTML charset declaration.
- [Doctor](docs/doctor.md#package) detects SQLite builds that lack the JSON
  functions used by Rules and Resume, even when the version supports `STRICT`.
- The [Skill](docs/skill.md) recognises named Workspaces outside a project.
  Its SQL examples check whether a Rule is enabled and explain how a Page's
  encoding affects Link queries. An outdated Skill in a home folder produces
  one notice when that folder is also the current directory.
- A detached Crawl starts even when the Workspace contains `openlinx.py`.
  Resume of an external copy avoids suggesting an unrelated Workspace
  for credentials, including when a symbolic link points to the copy.
- A quoted `>` in an HTML tag no longer cuts off the charset declaration.
  Non-breaking spaces in robots meta text stay part of the directive.
- A 429 or 503 with an `asctime` date in `Retry-After` now pauses the
  host until the GMT deadline, subject to the 120-second cap.
- Both installers show how to put the verified `linx` first when another
  copy takes precedence on PATH. An existing user Skill cannot be the
  destination for the CLI. PowerShell reports missing `-Package` values
  with exit code 2. The shell installer rejects a second `--package`
  before it changes the installation.
- Resume hints keep the selected file and an explicit `--workspace` when
  a recovered copy shares a Crawl ID with the original.
- `linx stop --wait 1` checks for a stop during that second. A detached
  Crawl logs `crawl_started` before a SQLite journal warning.
- `linx issues <rule-id> --format table` shows the recorded Rule even when
  filters exclude every Affected URL. Wide tables show each item's fields
  in order. With `--limit 0`, table and JSON Lines output report a count
  even for an empty list.
- A recovered Seed can still redirect from `www` to the main site after
  a robots.txt outage. Long network waits now schedule probes as needed.
- Slow writes no longer bunch request starts together under `--rate`.
  The last available URL cannot trigger competing robots.txt requests
  for multiple origins.
- An overlong Seed reports the 2,000-character URL limit before matching
  patterns.

See the [candidate notes](docs/releases/v0.1.0rc1.md) for trial instructions,
known risks and release checks.
