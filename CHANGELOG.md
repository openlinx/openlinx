# Changelog

## Unreleased — 0.1.0rc1

The first public pre-release is in qualification. These are changes since
the [6 December source baseline](https://github.com/openlinx/openlinx/tree/c0162dc3).

### Added

- [Install from a local wheel](README.md#linux-and-macos) on Linux or
  macOS. Preview the changes with `--dry-run` and check the installed CLI
  with Doctor. The installer uses [`--require-missing`](docs/skill.md#protect-an-existing-skill)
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

- Page preparation runs in a process pool by default. The
  [benchmark record](docs/benchmarks.md) distinguishes HTTP Crawls from
  Writer-only measurements.
- New Crawl files use a `WITHOUT ROWID` Links table and a composite target
  and type index. See [Store compatibility](docs/crawl-store.md) before
  continuing an older Crawl.
- The [release workflow](docs/releasing.md) checks tag and source identity,
  compares builds and tests one wheel on Linux, macOS and Windows before
  publication.

See the [candidate notes](docs/releases/v0.1.0rc1.md) for trial instructions,
known risks and outstanding checks.
