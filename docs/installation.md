# Install OpenLinx

OpenLinx 0.1.0rc1 is an unpublished release candidate. The download
commands below will work once the release assets are public. For now,
[set up a checkout](../CONTRIBUTING.md#set-up) to try the CLI. This
checkout supports `sh scripts/install.sh --help` and
`sh scripts/install.sh --dry-run` for inspecting the installation plan.

## Linux and macOS

After publication, run this in a POSIX shell as your regular user. It
downloads the whole script for the selected tag before passing it to sh.
Only run downloaded code you trust.

```sh
(s=$(curl -fsSL https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh) && [ -n "$s" ] || exit 1; sh -c "$s" sh)
```

The installer uses uv to install `openlinx==0.1.0rc1` with Python 3.14.
It can install uv, change your shell startup files to put `linx` on PATH
and offer the OpenLinx Skill for detected agents.

### Inspect the script first

Download the script in a new, empty directory.

```sh
curl -fsSL https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh -o install.sh
```

If the download fails or the file is empty, stop. Review `install.sh`
in an editor. To preview changes without installing anything, run

```sh
sh install.sh --dry-run
```

To install after reviewing the plan, run `sh install.sh`. With a script
on standard input, the form is `sh -s -- <options>`. For example, to
preview a local wheel without changing startup files, run

```sh
sh -s -- --dry-run --no-modify-path --package "./openlinx-0.1.0rc1-py3-none-any.whl" < install.sh
```

| Option | Effect |
|---|---|
| `--dry-run` | Print planned commands and questions. Leave the user profile and cache unchanged. |
| `--yes`, `-y` | Install missing Skills for detected agents without asking. |
| `--no-skill` | Skip all Skill actions, including with `--yes`. |
| `--package` | Supply a local wheel path or a pinned package as the next argument. This requests a reinstall and can replace a newer version. |
| `--no-modify-path` | Keep startup files unchanged. Use the printed PATH command in the current terminal. |
| `--help` | Show usage and removal instructions. |

A default run keeps an equal or newer uv installation of OpenLinx.
The plan checks for uv on PATH, in `UV_INSTALL_DIR` and `XDG_BIN_HOME`,
then in `~/.local/bin`. For uv older than 0.9.0 it proposes an update.
