#!/bin/sh
# Install OpenLinx for the current user with uv.
set -eu

usage() {
    printf '%s\n' 'usage: sh install.sh [--yes|-y] [--no-skill] [--package <spec>] [--no-modify-path] [--dry-run] [--help]'
}

invalid_option() {
    printf 'error: %s\nhint: run with --help for available options\n' "$1" >&2
    usage >&2
    exit 2
}

PYTHON_VERSION=3.14
OPENLINX_VERSION=0.1.0rc1
MIN_UV_VERSION=0.9.0
skills=yes
accept=no
modify_path=yes
package=
dry_run=no
show_help=no
while [ "$#" -gt 0 ]; do
    case "$1" in
        --package)
            [ "$#" -ge 2 ] && [ -n "$2" ] || invalid_option '--package requires a value'
            case "$2" in -*) invalid_option '--package requires a value' ;; esac
            package=$2
            shift ;;
        --help) show_help=yes ;;
        --dry-run) dry_run=yes ;;
        --no-modify-path) modify_path=no ;;
        --yes|-y) accept=yes ;;
        --no-skill) skills=no ;;
        *) invalid_option "unknown option: $1" ;;
    esac
    shift
done

if [ "$show_help" = yes ]; then
    usage
    printf '%s\n' \
        'Install OpenLinx in your user profile with uv.' \
        '  --yes, -y         Install missing Skills for detected agents without prompting.' \
        '  --no-skill        Skip Skill installation even with --yes.' \
        '  --package <spec>  Reinstall a local wheel or a pinned OpenLinx package.' \
        '  --no-modify-path  Leave shell startup files unchanged.' \
        '  --dry-run         Show the plan without installing or downloading anything.' \
        '  --help            Show this help.' \
        '' \
        'To remove OpenLinx, run uv tool uninstall openlinx.' \
        'Remove ~/.claude/skills/openlinx, ~/.agents/skills/openlinx and any project copies.' \
        'Crawl data in ~/.openlinx/ and project .openlinx/ folders stays until you delete it.' \
        'To remove uv, see https://docs.astral.sh/uv/getting-started/installation/#uninstallation'
    exit 0
fi

find_uv() {
    command -v uv && return
    for dir in "${UV_INSTALL_DIR:-}" "${XDG_BIN_HOME:-}" "$HOME/.local/bin"; do
        if [ -n "$dir" ] && [ -f "$dir/uv" ] && [ -x "$dir/uv" ]; then
            printf '%s\n' "$dir/uv"
            return
        fi
    done
    return 1
}

fail() {
    printf 'error: %s\nhint: %s\n' "$1" "$2" >&2
    exit 1
}

uv_supported() {
    info=$("$uv" --version) || fail 'cannot read uv version' 'check your uv installation'
    awk -v line="$info" -v minimum="$MIN_UV_VERSION" 'BEGIN {
        split(line, fields, " ")
        if (fields[1] != "uv" || fields[2] !~ /^[0-9]+[.][0-9]+[.][0-9]+$/) exit 2
        split(fields[2], actual, "[.]")
        split(minimum, wanted, "[.]")
        for (i = 1; i <= 3; i++)
            if (actual[i] != wanted[i]) exit (actual[i] < wanted[i])
    }' || {
        [ "$?" -eq 1 ] && return 1
        fail "cannot interpret $info" 'check your uv installation'
    }
}

escape_for_quotes() {
    printf '%s\n' "$1" | sed 's/["$`\\]/\\&/g'
}

plan_skill() {
    [ -d "$HOME/.$1" ] || command -v "$1" >/dev/null || return 0
    detected=yes
    if [ -e "$3" ] || [ -L "$3" ]; then
        return 0
    fi
    if [ "$accept" = yes ]; then
        printf 'would run: linx skill install --target %s\n' "$1"
    else
        printf 'would ask: Install the OpenLinx Skill for %s? [Y/n]\n' "$2"
    fi
}

UV_INSTALLER=https://astral.sh/uv/install.sh
uv=$(find_uv) || uv=
if [ "$dry_run" = yes ]; then
    if [ -z "$uv" ]; then
        prefix=
        if [ "$modify_path" = no ]; then
            prefix='UV_NO_MODIFY_PATH=1 '
        fi
        printf "would run: s=\$(curl -fsSL %s) && [ -n \"\$s\" ] && %ssh -c \"\$s\" sh\n" \
            "$UV_INSTALLER" "$prefix"
    elif ! uv_supported; then
        printf '%s\n' 'would run: uv self update'
    fi
    if [ -n "$package" ]; then
        case "$package" in
            *[!a-zA-Z0-9_./=+-]*) argument="\"$(escape_for_quotes "$package")\"" ;;
            *) argument=$package ;;
        esac
        printf 'would run: uv tool install --python %s --reinstall %s\n' "$PYTHON_VERSION" "$argument"
    else
        printf 'would run: uv tool install --python %s openlinx==%s\n' "$PYTHON_VERSION" "$OPENLINX_VERSION"
    fi
    if [ -n "$uv" ]; then
        bin=$("$uv" tool dir --bin) || fail 'cannot find the tool bin directory' 'check uv tool dir --bin'
    else
        bin=${UV_TOOL_BIN_DIR:-${XDG_BIN_HOME:-"$HOME/.local/bin"}}
    fi
    case ":$PATH:" in
        *":$bin:"*) ;;
        *)
            if [ "$modify_path" = yes ]; then
                printf '%s\n' 'would run: uv tool update-shell'
            fi
            # The user may paste this line into a shell that expands the real PATH.
            escaped=$(escape_for_quotes "$bin")
            printf "would run: export PATH=\"%s:\$PATH\"\n" "$escaped" ;;
    esac
    printf '%s\n' 'would run: linx --version' 'would run: linx doctor --format table'
    if [ "$skills" = yes ]; then
        detected=no
        plan_skill claude 'Claude Code' "$HOME/.claude/skills/openlinx"
        plan_skill codex Codex "$HOME/.agents/skills/openlinx"
        if [ "$detected" = no ]; then
            printf "%s\n" "would run: echo 'Install the Skill later with linx skill install'"
        fi
    fi
    exit 0
fi

printf '%s\n' 'error: installation is not available in this build' 'hint: use the local wheel' >&2
exit 1
