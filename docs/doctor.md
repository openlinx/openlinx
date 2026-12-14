# Doctor

Run `linx doctor` to check the installation, the selected Workspace and
connectivity to a Crawl target. See [troubleshooting](troubleshooting.md)
for first-run symptoms and next steps.

## Read the report

Doctor reports JSON by default. Use `--format table` to read one row per check,
with its id, status, message and suggested fix. Use `--url` to set the HTTP or
HTTPS target for connectivity checks. The default target is `https://example.com/`.

An `ok` check passed. Warnings alone leave the exit code at 0.
If a check reports `fail`, Doctor keeps the full report on stdout, names the
failed checks in one `doctor_checks_failed` diagnostic on stderr and exits 1.
An invalid target exits 2 and leaves stdout empty.

## Python

The `python` check measures the interpreter that runs the Command. In JSON,
`details.version` gives its version and `details.executable` gives its path.
Python 3.12 through 3.14 returns `ok`. For other versions, the check suggests
reinstalling OpenLinx with a supported interpreter. Select the intended
OpenLinx version when reinstalling. See the
[installation instructions](../README.md#install).

## Package

The `package` check reports the version of the OpenLinx installation running
Doctor and the directory it loads from in `details.version` and
`details.location`.
The SQLite version reported in `details.sqlite_version` comes from the
SQLite library used by the running interpreter.

It imports the Crawl's `aiohttp`, `brotlicffi`, `msgspec`, `psutil` and
`selectolax.lexbor` modules and the Fetcher's Zstd provider. The default Page
executor uses `psutil` to size the pool and track its processes. The
`selectolax.lexbor` import must provide the HTML parser used by a Crawl.
Python 3.12 and 3.13 use `backports.zstd`. Python 3.14 uses `compression.zstd`.
If any of these imports fail, Doctor names the modules and suggests reinstalling.

The check runs after the CLI loads. An import failure in a startup dependency
such as `orjson` can stop Doctor before it produces a report. See the
[installation instructions](../README.md#install).

SQLite 3.37 or later is required to open Crawl files that use `STRICT`
tables. Doctor reports an older SQLite version as a failure and suggests
reinstalling with a supported Python that supplies a recent SQLite library.

## PATH

The `path` check runs `--version` on the first `linx` on PATH. On Windows
it looks for `linx.exe`. JSON shows the chosen executable and its version in
`details.command_path` and `details.command_version`. If a different version
comes first, put the directory for the intended installation earlier on PATH.
If you installed with uv and no executable is found, run `uv tool update-shell`
and open a new terminal.

## Workspace

The `workspace` check uses `--workspace` when supplied. Otherwise it looks
upward for the nearest Workspace and uses the global Workspace if none is
found. Its details show the path, whether the folder exists and how it was
selected (`flag`, `local` or `global`).

Doctor loads the Workspace settings, checks that Crawl data can be written
and removes the temporary probe as soon as the check ends. For an existing
Crawl data directory, Doctor creates and removes a temporary file there.
For a missing directory, it creates and removes a temporary folder in the
nearest existing parent. Doctor creates no Workspace and leaves settings,
Crawls and installed Skills untouched. A missing Workspace can pass if it
can be created. If the settings cannot be loaded, review the named settings
file. If the data location is blocked, use `--workspace` to select a writable
location. Run `linx init` to set up a new Workspace.

## WAL

The `wal` check uses the same `[store].journal_mode` decision as a new Crawl.
On a local disk the default `auto` uses WAL. An explicit `delete` setting
passes as well. When Store falls back to a rollback journal for a network
location, queries wait while a Crawl writes. Use `--workspace` to select a
local Workspace, or run `linx init` on a local disk.

For a Workspace in the current folder, run

```sh
linx doctor --workspace .
```

When Workspace discovery fails or settings cannot be loaded, `workspace`
has status `fail` and reports the cause. The `wal` check has status `warn`,
points to `workspace` and reports null for `details.setting` and
`details.journal_mode`.

## Network

The `network` check attempts a TCP connection to the HTTP or HTTPS target
or the selected Crawl proxy. The ten-second deadline includes resolving
the TCP peer's host name when needed. The check reports `ok` if TCP connects
and `fail` if the attempt fails. The report shows the target URL, elapsed
milliseconds, the proxy source and any failure reason.

Doctor uses a nonempty `[crawl].proxy` from `openlinx.toml` first. Otherwise
it uses `HTTP_PROXY` or `HTTPS_PROXY` for the target scheme unless `NO_PROXY`
excludes the target. JSON reports `settings`, `env` or `none`. Proxy passwords
appear as `***`. A missing settings file uses the normal defaults.

If Workspace discovery fails or settings cannot be loaded, Doctor skips
DNS, TCP and the TLS handshake for the connectivity checks. Both `network`
and `tls` report `warn`. In JSON, `network.details.elapsed_ms`,
`network.details.proxy.source` and `network.details.proxy.url` are null.
See the `workspace` check for the cause. Doctor prints the full report
and exits 1.

If the write probe fails after the settings load, `workspace` reports
`fail` and Doctor still checks connectivity using the loaded settings.

Doctor opens no Crawl and sends no origin HTTP request. For HTTPS through a
proxy, it sends CONNECT to the proxy before checking the origin certificate.
It also verifies the proxy certificate when the proxy URL uses HTTPS.
Using `--url` lets you check a local listener or a server you intend to crawl.
If Codex blocks the connection, approve network access for the Command or set
`network_access = true` in `[sandbox_workspace_write]` in `~/.codex/config.toml`.

## TLS

The `tls` check uses the Crawl's TLS configuration. JSON identifies the system
trust store as `system` or the certifi bundle as `bundled`. If neither trust
source can load, the value is null. A successful HTTPS handshake verifies the
target's certificate and host name. Plain HTTP and an unreachable peer produce
a warning because the check had no HTTPS handshake to verify.

A TLS failure includes the error and its classification
(`certificate_verify_failed`, `handshake_failed` or `timeout`). If an approved
proxy or antivirus inspects TLS, ask its administrator to verify the
certificate and the trust source in the report. Changes to the operating
system trust store apply when Doctor uses `system`. With `bundled`, Doctor
loads the certifi bundle. On macOS, the hint may also mention the python.org
installer's **Install Certificates** step.

## Skill

`skill.claude` and `skill.codex` inspect the home installations.
`skill.claude.project` and `skill.codex.project` inspect the installations
relative to the current folder. Each row gives the directory, installed
version if stamped, and CLI version. An absent installation directory passes
and lists the corresponding installation command. If the directory exists
without `SKILL.md`, Doctor warns and names the directory. Review it and move
it outside the agent's `skills` directory before installing. The ordinary
installer skips this destination even if it is empty.

An older Skill warns and suggests reinstalling it. A newer Skill warns and
suggests `uv tool upgrade openlinx`. A file without a recognised stamp warns
and offers the matching `linx skill install` command with `--force`. Review
the existing Skill before forcing replacement.

A Skill that Doctor cannot inspect warns with the path and the reason. Check
permissions and use a regular directory for the installed Skill.
