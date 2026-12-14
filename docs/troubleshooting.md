# Troubleshoot your first Crawl

Start with `linx --version`. If a proxy is mandatory, check
[how Doctor chooses the route](doctor.md#network) before running it.
Where the connection is allowed, run `linx doctor --format table --url <url>`
from the intended Workspace with an address you have permission to test. Use the
default JSON output for the detail fields below. See [Doctor](doctor.md)
for what each check measures.

## Installation and Workspace

| Symptom | Check | Safe action and expected result |
|---|---|---|
| `linx` is missing or an older version runs | Use `command -v linx` in a Linux or macOS shell, `Get-Command linx -All` in PowerShell, or `where.exe linx` in Windows Command Prompt. | Use the PATH setup for the installer you used, then open a new terminal. `linx --version` should report the version you installed. See the [installation instructions](../README.md#install). |
| Doctor reports a `python` or `package` failure | In JSON, check the interpreter under `python` and the installation location under `package`. | Repair that installation with a supported Python and the intended OpenLinx version. Rerun Doctor and check that both rows pass. |
| The Workspace is unexpected or fails its check | Read `workspace.details.path`, `source` and the message. | Correct the named settings file or use `--workspace` to select the intended location. Use `linx init` in a new project folder to set it up. Rerun Doctor and verify the selected path. See [Workspace setup](workspace.md#creating-a-workspace-linx-init). |
| The `wal` check warns about a network location | Check `wal.details.journal_mode`. | If you need to query while a new Crawl writes, choose a Workspace on a local disk. Check the [WAL result](doctor.md#wal) in that Workspace before starting the Crawl. |

## Network and certificates

| Symptom | Check | Safe action and expected result |
|---|---|---|
| `network` warns that the check was skipped | Read the `workspace` message. The JSON field `network.details.proxy.source` is null. | Fix the settings error or select the intended Workspace. Rerun Doctor and check the reported proxy source. See [Doctor's network check](doctor.md#network). |
| `network` fails | Check the target, `network.details.proxy.source` and the error. | Verify the expected proxy and network permissions. In a sandbox, use the approval for this Command if available. Rerun and check that the expected peer is reachable. See [Doctor's network check](doctor.md#network). |
| `network` passes and `tls` fails | Check `tls.details.error_kind` and `trust_source`. | For a certificate error, have the server or proxy administrator verify the certificate and the trust source Doctor uses. Keep verification enabled. Rerun against the HTTPS URL to confirm `tls` passes. A TLS warning for an HTTP URL is expected. See [Doctor's TLS check](doctor.md#tls). |

## Background Crawls

| Symptom | Check | Safe action and expected result |
|---|---|---|
| `detach_unconfirmed` or `detach_failed` | Look for `hint` or the log path in the response. | For `detach_unconfirmed`, run the Status command in `hint` before starting another Crawl. Keep the selected file path and any `--workspace` argument. For `detach_failed`, read the given log locally to find the startup error. |
| Windows reports `job_may_end_crawl` | In PowerShell, run the Status command from `hint` to check the selected Crawl. | Monitor a running Crawl. If the session ends and Status reports `interrupted`, use Resume from a normal terminal. Future Crawls that need to survive the session can start there. |

See [Crawl control](crawl-control.md) for background admission, Status, Stop and Resume.
