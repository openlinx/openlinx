## Why

After installing OpenLinx, a person needs to know which version is ready and how
to try a small Crawl. The current help lists Commands but leaves the person to
work out how to start a Crawl and inspect its results.

## What Changes

- End a successful Linux, macOS or Windows install with the verified version,
  Doctor and Skill outcomes, any necessary PATH guidance and copyable examples.
  Show an agent request when this run installed a Skill. Leave dry runs and
  failures on their existing paths.
- Give `linx`, `linx --help`, `openlinx` and `openlinx --help` a one-screen
  guide when stdout is a terminal. **BREAKING** for readers of terminal output
  that expect `Usage:` first. The guide opens with the name and version.
- Keep the complete help byte for byte in files and pipes. Preserve individual
  Command help, `--version`, `linx commands`, results, diagnostics and exit codes.
- Display `linx crawl https://example.com/ --max-urls 10`, `linx summary --format table`
  and `linx issues --format table` in order. Only the user starts a Crawl.
  No Command, flag or MCP tool is added. Only root help changes in the CLI.

## Capabilities

### New Capabilities

- `first-run` covers the final installation message and its examples after the
  installer has established the outcome.

### Modified Capabilities

- `cli-contract` specifies the terminal view, redirected help and script names.
- `workspace` limits the use of terminal signals to the presentation of root
  help on a terminal. Settings and the proxy list remain unchanged.

## Non-goals

- The [v0.1 installers](../100-add-installers/proposal.md) retain responsibility
  for downloads, version selection, PATH updates, Doctor and Skill installation.
- [Revisit the MCP server](../../../ROADMAP.md#priorities-after-rc1)
  when a specific client needs it.
- [v0.2](../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph)
  covers List and Sitemap modes, Segments and HTML reports.

## Impact

The CLI help callback and output boundary select the view. Both installer scripts
print the final message. The CLI guide, README and existing CLI and installer
tests follow those changes. Include both updated scripts in the same release
bundle before qualifying it. There is no new dependency, configuration file,
network operation or stored state.
