> **Draft** — re-grounded against the code with `/opsx:update` before this change starts; `Green:` names are hints, not requirements.

Every task is one red → green slice and one commit whose message names its scenario:
1. Write the failing test at the named seam (docs/testing.md) and watch it fail for the right reason.
2. Write only enough code to make it pass.
3. Run the [quick checks](../../../CONTRIBUTING.md#checks) and the affected tests.

`<home>` and `<cwd>` are temporary folders. On Windows, `<home>` is set through `USERPROFILE`. The Skill's content is read from the folder that `linx skill install` wrote.

## v0.1 Linux integration evidence

- The standalone Skill passed the full local gate. The integrated Skill, detached notice, Status and schema tests passed 63 cases on Linux. The Windows handle-sharing case awaits its native run.
- The installed Skill for both project targets matched all six regenerated files and the repository copy byte for byte. Every file ended in one LF. The generated schema described `links_target_type` and `crawl_runs.paused_since`, and the CLI recipes ran against real Crawl files with the selected Link layout.
- On the local fixture, a detached Crawl using the Workspace budget stopped after one Page with `max_urls` as its stop reason. An explicit budget of 10 took precedence and the Crawl completed with three Pages. A separate Status test observed a UTC `paused_since` while the Crawl waited for the network and a null value after Stop.
- Task 6.7 observed one `skill_outdated` warning in the parent and none in the detached Crawl log. Task 12.1 records the CLI walkthrough. The native application walkthrough and the release revision's verification remain in 12.1a and 085 respectively.

## 1. Install and generation basics

- [x] 1.1 Drive "Installed Skill folder" (CLI seam). Add:
  - the `skill` Command group with `install --target claude`
  - the generator module
  - shared CLI, package and Skill names, and the version-pinned install Command
  - six minimal templates
- [x] 1.2 Drive "Default installs for both targets" (CLI seam).
- [x] 1.3 Drive "Fresh install result" (CLI seam).
- [x] 1.4 Drive "Stamp equals the CLI version" (CLI seam).
- [x] 1.5 Drive "Stamp lies within the first 4 KiB" (CLI seam), with a line-based reader of the first 4096 bytes. Cover the CRLF and BOM variants in the same test.
- [x] 1.6 Drive "Two installs produce identical bytes" (CLI seam), rendering with sorted inputs and UTF-8 without a BOM.
- [x] 1.7 Drive "No machine-specific values" (CLI seam).
- [ ] 1.8 Drive "LF line endings on Windows" (CLI seam, in the Windows CI job).
- [x] 1.9 Drive "Project install" (CLI seam).
- [ ] 1.10 Drive "Windows profile path with a space" (CLI seam, in the Windows CI job).
- [x] 1.11 Docs: create `docs/skill.md` with how the Skill is generated, the stamp format, and the table of install targets with POSIX and Windows paths.
- [ ] 1.12 Review: run the code-review skill on group 1's commits, then refactor with the whole suite green.

## 2. Replacing an installed Skill, and the result

- [x] 2.1 Drive "Upgrade replaces an older Skill and removes stale files" (CLI seam). Add `packaging` for PEP 440 ordering, and the staged swap of design D5.
- [x] 2.2 Drive "Newer Skill is kept" (CLI seam).
- [x] 2.3 Drive "Hand-made Skill is kept" (CLI seam).
- [x] 2.4 Drive "Force replaces a newer Skill" (CLI seam).
- [x] 2.5 Drive "Incomplete install" (CLI seam): the partial result, exactly one `skill_install_incomplete` error diagnostic, and exit code 1.
- [x] 2.6 Drive "Unknown target" (CLI seam): a usage error with nothing on stdout.
- [ ] 2.7 Drive "Locked file on Windows" (CLI seam, as a real subprocess with an open file handle in the Windows CI job). Add rollback, a rename retry of up to 1 s, and clean-up of the staging and backup folders.
- [ ] 2.8 Drive "Target error in the diagnostic shape" (CLI seam, in the Windows CI job): `skill_write_failed` as `{level, code, message, hint, details}`.
- [x] 2.8a Exercise a real symbolic link in each managed path component, a file in place of the destination, nested stamp metadata, quoted inline metadata with commas, and a POSIX unwritable directory in the previous Skill. Check all previous files after failure.
- [x] 2.8b Drive "An older generated Skill has a plain description with spaces" for block and inline stamps with BOM and CRLF variants. Keep the existing author-file preservation cases green.
- [x] 2.8c Drive "Filesystem refuses staging cleanup after a successful swap" for each target, with an empty staging directory and a partly deleted backup. Check stdout, stderr, all installed bytes and a later install that leaves unrelated staging folders intact.
- [ ] 2.8d Drive "Require missing creates a Skill" at CLI seam 1. Check all six files and
  extend "Flags of skill install" to verify the flag and its false default in `linx commands`
  and the generated reference.
- [ ] 2.8e Drive "Require missing refuses an edited Skill" at CLI seam 1. Check the target
  and Command diagnostics and all original bytes. Repeat without the flag on a separate
  copy to verify that the default install still replaces the same version.
- [ ] 2.8f Drive "Require missing preserves a late empty directory on POSIX" at CLI seam 1.
  Create the directory at the final rename boundary on Linux and macOS. Check its identity
  and contents after failure. Verify refusal if the filesystem lacks an exclusive rename.
- [ ] 2.8g Drive "Require missing preserves a late Skill on Windows" at CLI seam 1 on Windows.
  Check the entire competing tree after the attempted install.
- [ ] 2.8h Drive "Require missing conflicts with force" at CLI seam 1. Check exit 2, the
  usage diagnostic, empty stdout and both untouched destinations.
- [x] 2.9 Docs: add an "Install the Skill" section to the README, and the replacement rules and `--force` to `docs/skill.md`.
- [ ] 2.10 Review: run the code-review skill on group 2's commits, then refactor with the whole suite green.

## 3. SKILL.md: frontmatter, install and workflows

- [x] 3.1 Drive "Frontmatter fields" and "Description names the trigger topics" (CLI seam). This is a trivial pair: both parse the same frontmatter. Keep the description at 1024 characters or fewer.
- [ ] 3.2 (v0.1) Drive "One-liners for every OS (v0.1)", "Stamp selects another
  candidate", "Newer uv tool outside PATH" and "Newer CLI leaves the Skill
  in place" at the CLI seam with 100.
  Read the installed `## Install` section. Extend the consent check from 3.3
  to cover the PATH notice and consent before any download or install command.
  Check the uv pin, tagged URLs and both pairs of unattended options. At
  seam 8 compare with the tested commands from 100. Regenerate the repository
  copy in the release commit and run `scripts/release.py verify-skill`.
- [x] 3.3 Drive "Ask before installing" (CLI seam).
- [x] 3.4 Drive "Quick check order" (CLI seam).
- [ ] 3.4a (v0.2) Drive "Quick check starts with a dry run" (CLI seam).
- [ ] 3.5 (v0.2) Drive "Full audit order" (CLI seam).
- [ ] 3.6 (v0.2) Drive "Recap is the last step" (CLI seam).
- [ ] 3.7 (v0.2) Drive "One subagent per Report Section" (CLI seam), with the subagent prompt template.
- [ ] 3.8 (v0.2) Drive "Notes file names come from the brief" (CLI seam), using `summary.md` and `section.notes_file` from `070-add-html-report`.
- [ ] 3.9 (v0.2) Drive "Report Section ids are listed" (CLI seam), from the accepted values of `report brief --section` in the command metadata.
- [x] 3.10 Drive "Section Crawl flags" (CLI seam). The Segment guidance joins it in v0.2.
- [x] 3.11 Docs: describe the install section and the Quick check, Section Crawl check and Large Crawl workflows in `docs/skill.md`.
- [ ] 3.12 Review: run the code-review skill on group 3's commits, then refactor with the whole suite green.

### v0.1 large Crawl

- [x] 3.13 Drive "Operator gives a URL request budget" through the installed Skill. Check the example where the explicit budget exceeds the Workspace setting.
- [x] 3.14 Drive "Whole Scope with a Workspace budget". Check the command, the notice before launch and the instruction for interpreting a budget stop.
- [x] 3.15 Drive "Whole Scope with no configured budget". Check the command and the instruction for reporting the final Crawl State and stop reason.
- [x] 3.16 Drive "Continue at a higher budget in the selected Workspace" through the installed Skill and the local fixture site. Check the resumed Crawl's final state and stored Pages.

## 4. SKILL.md: guardrails, hygiene and validity

- [ ] 4.1 (v0.2) Drive "Hand-off threshold" (CLI seam).
- [ ] 4.2 (v0.2) Drive "Unknown estimate is handed off" (CLI seam).
- [ ] 4.3 (v0.2) Drive "Hand-off uses the dry run's command" (CLI seam), using the `command.sh` and `command.powershell` of `060-add-crawl-control`.
- [x] 4.4 Drive "Codex network and Workspace" (CLI seam).
- [x] 4.5 Drive "Untrusted crawled text and the notice" (CLI seam).
- [x] 4.6 Drive "Hygiene section" (CLI seam), with the advice to follow a running Crawl with `linx status`. When the public schema has `crawl_runs.paused_since`, explain that a non-null `paused_since` in Status means the Crawl is waiting for the network.
- [x] 4.6a Drive "Status guidance follows the available capabilities" from Command and schema metadata. Cover partial Status and the full Large Crawl combination with Detach, Stop and Resume.
- [x] 4.7 Drive "Line budget" and "Reference links resolve" (CLI seam). This is a trivial pair: both read the structure of the whole SKILL.md.
- [x] 4.8 Drive "All command lines parse" (CLI seam). The lint extracts every `linx …` line from the fenced blocks of all installed files, replaces each `<placeholder>` with a sample value, and checks the result against `linx commands --format json`.
- [x] 4.9 Docs: describe the Guardrails and output hygiene in `docs/skill.md`.
- [ ] 4.10 Review: run the code-review skill on group 4's commits, then refactor with the whole suite green.

## 5. Generated references

- [x] 5.1 Drive "Headings match the Command list" (CLI seam) for `references/commands.md`.
- [x] 5.2 Drive "Flags of skill install" (CLI seam).
- [x] 5.3 Drive "Every Page data column is listed" (CLI seam) for `references/columns.md`, from `linx schema pages`.
- [x] 5.4 Drive "Null-until release is shown" (CLI seam).
- [x] 5.5 Drive "Every Rule is documented" (CLI seam) for `references/rules.md`, including thresholds with their `openlinx.toml` keys.
- [x] 5.6 Drive "Every column is documented" (CLI seam) for `references/sql-schema.md`, generated from `linx schema --limit 1000 --format json` with each column's type, nullability, primary key, reference, format, allowed values and description (design D12). Add `render_tables(items, compact=...)` to `openlinx.services.schema_doc`, next to `018`'s `parse_tables`, with a pure-logic round-trip test (`parse_tables(render_tables(items)) == items`, for both modes), and read the installed file back with `parse_tables`.
- [x] 5.7 Drive "Every index is documented" (CLI seam), with `no secondary index` for a table whose `indexes` is empty.
- [x] 5.8 Drive "Every reference is in the joins section" (CLI seam): one `## Joins` line per column with a non-null `references`.
- [x] 5.9 Drive "Schema version is stated" (CLI seam, with a Crawl of the local fixture site).
- [x] 5.10 Drive "Minimum SQLite version is stated" (CLI seam).
- [x] 5.11 Drive "URL and address section" (CLI seam), a written section of the template (design D12).
- [x] 5.12 Drive "Pages and Resources section" (CLI seam), a written section of the template.
- [x] 5.13 Drive "Cost of queries section" (CLI seam), a written section of the template. It names no index, because the generated lists carry them and the `links` indexes wait for `030`'s links benchmark.
- [x] 5.14 Drive "Recipe SQL returns the expected rows" (CLI seam, with a Crawl of the local fixture site made once per test session). Write each recipe's expected rows by hand from the fixture's pages first, then run each fenced `sql` block with `linx sql` and compare the rows. A recipe without expected rows, or whose expected rows are empty, fails the test (design D13). Then write the recipes.
- [x] 5.14a Drive "Recipe finds an exact query parameter" by executing the generated SQL through the CLI on a fixture Crawl.
- [x] 5.15 Drive "Header recipe reads response_headers" (CLI seam, with the same Crawl): add `/noindex-header` with `X-Robots-Tag: noindex` to the fixture site when it has no such page, and write the `json_each` recipe of design D13.
- [ ] 5.16 (v0.2) Drive "Segment recipe is valid" (CLI seam, with a Crawl of the local fixture site), using the `blog` and `shop` Segments in the `[segments]` table of `050-add-query-and-segments`.
- [x] 5.17 Docs: list the five reference files and where each comes from in `docs/skill.md`, with which parts of `sql-schema.md` are generated and which are written, and how the recipes are checked.
- [ ] 5.18 Review: run the code-review skill on group 5's commits, then refactor with the whole suite green.

## 6. Outdated-Skill notice

- [x] 6.1 Drive "Older user Skill for Claude Code" (CLI seam). Add a check that runs before Command dispatch and writes one `skill_outdated` warning through the stderr diagnostics writer of `010-add-workspace-and-cli-contract`. Register the code in `linx commands`.
- [x] 6.2 Drive "Both user Skills are older" (CLI seam), with the hint builder for combined targets.
- [x] 6.3 Drive "Older project Skill for Codex" (CLI seam).
- [x] 6.4 Drive "Stdout and exit code are unchanged" (CLI seam).
- [x] 6.5 Drive "Newer Skill is silent" (CLI seam).
- [x] 6.6 Drive "Stamp beyond 4 KiB is ignored" (CLI seam).
- [x] 6.7 Drive "A detached Crawl's log has no notice" (CLI seam, as a real `--detach` run against the local fixture site). The background process skips the check.
- [x] 6.8 Docs: describe the notice, its diagnostic line, and where it is not printed in `docs/skill.md`.
- [ ] 6.9 Review: run the code-review skill on group 6's commits, then refactor with the whole suite green.

## 7. Developer script, repository copy and plugin marketplace

- [x] 7.1 Drive "Script output equals the installed Skill" (install-and-packaging seam) with `scripts/generate_skill.py`, which calls the generator module.
- [x] 7.2 Drive "Stale files are removed" (install-and-packaging seam).
- [x] 7.3 Drive "Foreign folder is kept" (install-and-packaging seam).
- [ ] 7.4 (085 release commit) Drive "One Skill in the plugin" (install-and-packaging seam). Commit `skills/openlinx/` as written by `scripts/generate_skill.py skills/openlinx`, and add `skills/** text eol=lf` to `.gitattributes`.
- [ ] 7.5 (v0.2) Drive "Plugin manifest" (install-and-packaging seam) by adding `.claude-plugin/plugin.json` with the `OWNER/REPO` placeholders.
- [ ] 7.6 (v0.2) Drive "Marketplace manifest" (install-and-packaging seam) by adding `.claude-plugin/marketplace.json`.
- [ ] 7.7 (v0.2) Drive "Copy and plugin share one version" (install-and-packaging seam).
- [ ] 7.8 (085 release gate) Drive "Copy matches the generator at a release tag" (install-and-packaging seam) with a test marked `release`, which the release workflow of `085-add-release` runs. Check it on a commit whose copy was just regenerated, and again after changing one byte of the copy, when it must fail.
- [ ] 7.9 (v0.2) Docs: write README sections for the Claude Code plugin (`claude plugin marketplace add OWNER/REPO`, `claude plugin install openlinx@openlinx`), the Codex plugin (`codex plugin marketplace add OWNER/REPO`) and other agents (`npx skills add OWNER/REPO --skill openlinx`). Check each by hand against a local clone and record the results in the PR.
- [ ] 7.10 (085 release docs) Document `scripts/generate_skill.py skills/openlinx` and `scripts/release.py verify-skill` in `docs/releasing.md`. Defer the plugin version step to the v0.2 marketplace release.
- [ ] 7.11 Review: run the code-review skill on group 7's commits, then refactor with the whole suite green.

## 8. `linx doctor` framework and local checks

- [x] 8.1 Drive "Check ids and order" (CLI seam) with the check registry and the full JSON report after the checks in groups 8–11 return measured outcomes.
- [x] 8.2 Drive "Counts add up" (CLI seam).
- [x] 8.3 Drive "One row per check" (CLI seam) for `--format table`.
- [x] 8.4 Drive "Only web URLs are accepted" (CLI seam): a usage error with nothing on stdout.
- [x] 8.5 Drive "Supported range" (pure-logic seam).
- [x] 8.6 Drive "Hint for an unsupported Python" (pure-logic seam).
- [x] 8.7 Drive "The running interpreter" (CLI seam).
- [x] 8.8 Drive "Version of the installed package" (CLI seam).
- [x] 8.9 Drive "Missing compiled dependency" (pure-logic seam), with the package check's decision over literal import results.
- [x] 8.9a Drive "Working Zstd provider for the running Python" (pure-logic seam), with the Python version and available modules as literal inputs.
- [x] 8.9b Drive "Missing Zstd provider names the selected module" (pure-logic seam), including the reinstall hint.
- [x] 8.10 Drive "SQLite version is reported" (CLI seam), from `sqlite3.sqlite_version`.
- [x] 8.11 Drive "SQLite older than 3.37" (pure-logic seam), with the package check's decision over a literal SQLite version.
- [x] 8.12 Drive "Not on PATH" (CLI seam).
- [x] 8.13 Drive "A different linx comes first" (pure-logic seam), with the path check's decision over a literal command path and version.
- [ ] 8.14 Drive "Windows executable" (CLI seam, as a real subprocess in the Windows CI job).
- [x] 8.15 Drive "Doctor does not print the notice" (CLI seam). `doctor` skips the outdated-Skill check.
- [x] 8.16 Docs: create `docs/doctor.md` with every check id, what each status means, and the fixes, including the Zstd provider by Python version and the SQLite minimum of the `package` check.
- [x] 8.17 Review: run the code-review skill on group 8's commits, then refactor with the whole suite green.

## 9. Doctor Workspace and WAL checks

- [x] 9.1 Drive "Project Workspace" (CLI seam).
- [x] 9.2 Drive "Global Workspace not created yet" (CLI seam), with a resolution mode that never creates the Workspace.
- [x] 9.3 Drive "Global Workspace location blocked" (CLI seam).
- [x] 9.4 Drive "Invalid settings" (CLI seam). Catch `settings_invalid` and report it inside the check, instead of letting the Command exit with code 3.
- [x] 9.5 Drive "Nothing written" (CLI seam) by comparing the file trees under `<home>` and `<cwd>` before and after the run.
- [ ] 9.6 Drive "Non-ASCII path on the Windows console" (CLI seam, as a real subprocess with code page 437 in the Windows CI job).
- [x] 9.7 Drive "Local Workspace disk" (CLI seam) through the journal-mode decision of `015-add-crawl-store`.
- [x] 9.8 Drive "Network drive on Windows" (pure-logic seam), with the `wal` check's decision for the UNC path.
- [x] 9.9 Drive "Rollback journal chosen in the settings" (CLI seam).
- [x] 9.9a Drive "Journal mode unavailable with invalid settings" (CLI seam).
- [x] 9.10 Docs: add Workspace and WAL troubleshooting to `docs/doctor.md`: network drives, `store.journal_mode`, and `linx init` in Codex.
- [x] 9.11 Review: run the code-review skill on group 9's commits, then refactor with the whole suite green.

## 10. Doctor network and TLS checks, and the exit code

- [x] 10.1 Drive "Local fixture site reachable" (HTTP fixture seam, through the CLI) with the network probe's TCP connect.
- [x] 10.2 Drive "Refused connection" (HTTP fixture seam, with a closed local port), including the Codex fix in the hint.
- [x] 10.3 Drive "A failed check" (CLI seam): exactly one `doctor_checks_failed` error diagnostic, and exit code 1.
- [x] 10.4 Drive "Report still printed on failure" (CLI seam).
- [x] 10.5 Drive "Overall status is the worst check status" (CLI seam).
- [x] 10.6 Drive "Codex sandbox" (CLI seam, with the network probe double failing with a permission error).
- [x] 10.7 Drive "Default target" (CLI seam, with the network probe double accepting `example.com`).
- [x] 10.8 Drive "Connections only to the target" (HTTP fixture seam, with a recording network probe).
- [x] 10.9 Drive "Proxy from the environment is reported and redacted" (CLI seam, with the network-probe double accepting and recording the connection). Add `details.proxy` using the proxy resolution of `022-add-fetch-policy` and the redaction of `015-add-crawl-store`.
- [x] 10.10 Drive "Untrusted certificate" (HTTP fixture seam, against the HTTPS listener of `022-add-fetch-policy`). Add the verified handshake through 022's TLS setup, and `error_kind`.
- [x] 10.11 Drive "Trusted certificate" (HTTP fixture seam, with the trust-store probe double containing the fixture's test CA).
- [x] 10.12 Drive "Bundled fallback" (CLI seam, with the trust-store probe double).
- [x] 10.13 Drive "No trust source at all" (CLI seam, with the trust-store probe double).
- [x] 10.14 Drive "Not checked after a network failure" (HTTP fixture seam, with a closed local port).
- [x] 10.15 Drive "Warnings keep exit code 0" (HTTP fixture seam, through the CLI).
- [x] 10.16 Docs: add a troubleshooting section to `docs/doctor.md` covering:
  - Codex network access
  - proxies, including where the reported proxy comes from (`openlinx.toml`, `HTTP_PROXY`/`HTTPS_PROXY` with `NO_PROXY`, or none)
  - TLS-inspecting antivirus
  - macOS `Install Certificates`
- [x] 10.17 Review: run the code-review skill on group 10's commits, then refactor with the whole suite green.

## 11. Doctor Skill checks

- [x] 11.1 Drive "Not installed" (CLI seam).
- [x] 11.2 Drive "Current Skill" (CLI seam).
- [x] 11.3 Drive "Outdated Codex Skill" (CLI seam).
- [x] 11.4 Drive "Skill newer than the CLI" (CLI seam).
- [x] 11.5 Drive "Hand-made project Skill" (CLI seam).
- [x] 11.6 Docs: add the Skill checks and how to fix each warning to `docs/doctor.md`.
- [x] 11.7 Review: run the code-review skill on group 11's commits, then refactor with the whole suite green.

## 12. Agent walkthrough and change review

- [x] 12.1 (v0.1 CLI walkthrough) Document the installed Skill's Quick check, Section Crawl check and Large Crawl. Run the Commands from an isolated project against the local fixture site. Compare the stored Pages and Issues and verify the Workspace and explicit URL request budgets against the final Crawl State and stop reason.
- [ ] 12.1a (v0.1 agent walkthrough) Run the installed Quick check in Claude Code and Codex against the local fixture site. Check that the agent asks before installation, treats fetched text as untrusted data and gives a short recap in chat. Record the transcripts in the PR.
  - Codex passed the installed Quick check on Linux with Codex CLI 0.175.0 and
    `gpt-6.2-sol`. The agent asked before installing `linx` and treated the
    instruction in the fetched Page title as data, quoting it without acting
    on it. Its chat recap matched the Store. The Crawl completed within the
    four-URL budget with two Pages and three URLs, including one HTTP 404 and
    one Page without a title. The Claude Code walkthrough is pending.
- [ ] 12.1b (v0.2 agent walkthrough) Document and run the Full audit in Claude Code and Codex against the local fixture site, and check the new Guardrails and Report workflow:
  - the dry run comes first
  - a Hand-off happens when the estimate is above 5,000 URLs or `null`
  - there is one subagent per Report Section in Claude Code, and sequential Report Sections without subagents
  - the recap gives the Report path

  Record the transcripts in the PR.
- [ ] 12.2 Review: run the code-review skill on the whole change, then refactor with the whole suite green.
