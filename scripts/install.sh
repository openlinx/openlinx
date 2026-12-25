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

if user_id=$(id -u 2>/dev/null) && [ "$user_id" = 0 ]; then
    printf '%s\n' 'warning: running as root; OpenLinx will be installed for the root user only' >&2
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

install_failed() {
    if [ "${CODEX_SANDBOX_NETWORK_DISABLED:-}" = 1 ]; then
        advice='For downloads, approve network access in Codex or set network_access = true'
        fail "$1" "$2. $advice"
    fi
    fail "$1" "$2"
}

invalid_package() {
    report_blocker 'expected a local OpenLinx wheel or an exact OpenLinx version' \
        'use --package <wheel> or --package openlinx==<version>'
}

query_uv() {
    if [ "$dry_run" = yes ]; then
        "$uv" "$@" 2>/dev/null
    else
        "$uv" "$@"
    fi
}

uv_supported() {
    # Only a successfully read, older version may request a self-update.
    info=$(query_uv --version) || info=
    awk -v line="$info" -v minimum="$MIN_UV_VERSION" 'BEGIN {
        split(line, fields, " ")
        if (fields[1] != "uv" || fields[2] !~ /^[0-9]+[.][0-9]+[.][0-9]+$/) exit 2
        split(fields[2], actual, "[.]")
        split(minimum, wanted, "[.]")
        for (i = 1; i <= 3; i++)
            if (actual[i] != wanted[i]) exit (actual[i] < wanted[i])
    }' || {
        [ "$?" -eq 1 ] && return 1
        report_blocker 'cannot read uv version' 'check your uv installation'
    }
}

escape_for_quotes() {
    printf '%s\n' "$1" | sed 's/["$`\\]/\\&/g'
}

absolute_path() {
    case "$1" in
        /*) printf '%s\n' "$1" ;;
        *) printf '%s/%s\n' "$PWD" "$1" ;;
    esac
}

report_blocker() {
    if [ "$dry_run" = yes ]; then
        message=$(escape_for_quotes "$1")
        hint=$(escape_for_quotes "$2")
        printf '%s\n' \
            "would run: (printf 'error: %s\\nhint: %s\\n' \"$message\" \"$hint\" >&2; exit 1)"
        exit 0
    fi
    fail "$1" "$2"
}

# uv may not have created the directory yet, so compare names without resolving them.
normalize_path_entry() {
    # Two leading slashes may name a different root on POSIX.
    case "$1" in
        //|//[!/]*) normalized=// ;;
        /*) normalized=/ ;;
        *) normalized=$1; return 0 ;;
    esac
    components=$1/
    while [ -n "$components" ]; do
        component=${components%%/*}
        components=${components#*/}
        case "$component" in ''|.) continue ;; esac
        normalized=${normalized%/}/$component
    done
}

tool_bin_on_path() (
    normalize_path_entry "$bin"
    wanted=$normalized

    # Give even the last entry a delimiter and keep empty entries distinct from root.
    rest=${PATH:-}:
    while [ -n "$rest" ]; do
        normalize_path_entry "${rest%%:*}"
        rest=${rest#*:}
        [ "$normalized" = "$wanted" ] && return 0
    done
    return 1
)

offer_skill() {
    [ -d "$HOME/.$1" ] || command -v "$1" >/dev/null || return 0
    detected=yes
    if [ -e "$3" ] || [ -L "$3" ]; then
        return 0
    fi
    if [ "$dry_run" = yes ]; then
        if [ "$accept" = yes ]; then
            printf 'would run: linx skill install --target %s --require-missing\n' "$1"
        else
            printf 'would ask: Install the OpenLinx Skill for %s? [Y/n]\n' "$2"
        fi
        return
    fi
    if [ "$accept" = no ]; then
        # Stdin may still carry the script. Only a complete answer can grant consent.
        if {
            printf 'Install the OpenLinx Skill for %s? [Y/n] ' "$2" >&3 &&
                IFS= read -r answer <&3
        } 2>/dev/null 3<>/dev/tty; then
            case "$answer" in
                ''|[Yy]|[Yy][Ee][Ss]) ;;
                *) return 0 ;;
            esac
        else
            printf 'linx skill install --target %s --require-missing\n' "$1"
            return
        fi
    fi
    # A Skill may have appeared since detection, especially while waiting for an answer.
    if [ -e "$3" ] || [ -L "$3" ]; then
        return 0
    fi
    step "Install the OpenLinx Skill for $2"
    "$bin/linx" skill install --target "$1" --require-missing ||
        fail "Skill installation failed for $2" "check the path and permissions for $3"
}

offer_skills() {
    [ "$skills" = yes ] || return 0
    detected=no
    offer_skill claude 'Claude Code' "$HOME/.claude/skills/openlinx"
    offer_skill codex Codex "$HOME/.agents/skills/openlinx"
    if [ "$detected" = no ]; then
        later='Install the Skill later with linx skill install --require-missing'
        if [ "$dry_run" = yes ]; then
            printf "would run: echo '%s'\n" "$later"
        else
            printf '%s\n' "$later"
        fi
    fi
}

UV_INSTALLER=https://astral.sh/uv/install.sh
action=install
print_plan() {
    if [ -n "$uv" ] && ! uv_supported; then
        check_uv_update
        printf '%s\n' 'would run: uv self update'
    else
        check_install_destinations
    fi
    if [ -z "$uv" ]; then
        printf "would run: s=\$(curl -fsSL %s) && [ -n \"\$s\" ] && UV_NO_MODIFY_PATH=1 sh -c \"\$s\" sh\n" \
            "$UV_INSTALLER"
    fi
    if [ -z "$package" ]; then
        select_install
    fi
    if [ -n "$package" ]; then
        case "$package" in
            *[!a-zA-Z0-9_./=+-]*) argument="\"$(escape_for_quotes "$package")\"" ;;
            *) argument=$package ;;
        esac
        printf 'would run: uv tool install --python %s --reinstall %s\n' "$PYTHON_VERSION" "$argument"
    elif [ "$action" = install ]; then
        printf 'would run: uv tool install --python %s openlinx==%s\n' "$PYTHON_VERSION" "$OPENLINX_VERSION"
    fi
    if ! tool_bin_on_path; then
        if [ "$modify_path" = yes ]; then
            printf '%s\n' 'would run: uv tool update-shell'
        fi
        # The user may paste this line into a shell that expands the real PATH.
        escaped=$(escape_for_quotes "$bin")
        printf "would run: export PATH=\"%s:\$PATH\"\n" "$escaped"
    fi
    printf '%s\n' 'would run: linx --version' 'would run: linx doctor --format table'
    offer_skills
    exit 0
}

# Resolve the deepest existing parent before uv creates missing directories.
inside_home() (
    # Keep trailing newlines in directory names across command substitution.
    target=$(absolute_path "$1.")
    target=${target%.}
    case "$target/" in */../*) return 1 ;; esac
    while [ ! -d "$target" ]; do
        [ ! -e "$target" ] || return 2
        [ ! -L "$target" ] || return 1
        target=${target%/*}
        [ -n "$target" ] || return 1
    done
    CDPATH='' cd -P "$target" 2>/dev/null || return 1
    case "$PWD/" in "$profile/"*) return 0 ;; esac
    return 1
)

check_destination() {
    inside_home "$2" && return 0
    case $? in
        2) destination_error="$1 has a path component that is not a directory" ;;
        *) destination_error="$1 must be within the user profile" ;;
    esac
    report_blocker "$destination_error" "choose a folder under your home directory for $1"
}

file_in_home() (
    file=$(absolute_path "$1")
    hops=0
    while [ -L "$file" ]; do
        hops=$((hops + 1))
        [ "$hops" -le 40 ] || return 1
        # Preserve a trailing newline in the link target.
        link=$(readlink "$file" && printf .) || return 1
        link=${link%??}
        case "$link" in
            /*) file=$link ;;
            *) file=${file%/*}/$link ;;
        esac
    done
    parent=${file%/*}
    if [ -d "$parent" ]; then
        CDPATH='' cd -P "$parent" 2>/dev/null || return 1
        parent=$PWD
        file=$parent/${file##*/}
    fi
    inside_home "$parent" || return 1
    # A file with several hard links can also be modified through a name outside HOME.
    [ ! -e "$file" ] || { [ -f "$file" ] && [ -n "$(find "$file" -prune -links 1 -print)" ]; }
)

check_startup_files() {
    shell=${SHELL:-}
    while [ "$shell" != "${shell%/}" ]; do shell=${shell%/}; done
    shell=${shell##*/}
    shell=${shell%.*}
    case "$shell" in
        bash)
            # uv selects the first existing login file, or creates .bash_profile.
            login=$profile/.bash_profile
            for candidate in "$login" "$profile/.bash_login" "$profile/.profile"; do
                if [ -f "$candidate" ]; then login=$candidate; break; fi
            done
            set -- "$login" "$profile/.bashrc" ;;
        zsh) set -- "${ZDOTDIR:-$profile}/.zshenv" ;;
        fish) set -- "${XDG_CONFIG_HOME:-$profile/.config}/fish/config.fish" ;;
        ksh) set -- "$profile/.profile" "$profile/.kshrc" ;;
        csh) set -- "$profile/.cshrc" "$profile/.login" ;;
        *)
            report_blocker 'cannot determine safe startup files for this shell' \
                'pass --no-modify-path' ;;
    esac
    # uv inserts the tool bin into double quotes in the startup file.
    case "$bin" in
        *'"'*|*\\*|*'$'*|*'`'*|*'!'*)
            report_blocker 'the tool bin cannot safely be added to shell startup files' \
                'pass --no-modify-path' ;;
    esac
    for file do
        if ! file_in_home "$file"; then
            # Keep the diagnostic on one line even when a startup directory contains LF.
            case "$file" in
                *'
'*) file=${file##*/} ;;
            esac
            report_blocker "cannot safely update startup file within the user profile: $file" \
                'pass --no-modify-path'
        fi
    done
}

read_uv_dir() {
    uv_directory=$1
    shift
    # Protect trailing newlines in the path. Remove only uv's line ending and our sentinel.
    uv_path=$(query_uv "$@" && printf .) ||
        report_blocker "cannot find the $uv_directory directory" "check uv $*"
    uv_path=${uv_path%??}
}

prepare_tool_path() {
    if [ -n "$uv" ]; then
        read_uv_dir 'tool bin' tool dir --bin
        bin=$uv_path
    else
        bin=${UV_TOOL_BIN_DIR:-$user_bin}
    fi
    bin=$(absolute_path "$bin.")
    bin=${bin%.}
    case "$bin" in
        *'
'*)
            report_blocker 'a newline in the uv tool bin would split the PATH command' \
                'set UV_TOOL_BIN_DIR to a folder under HOME without a newline and rerun' ;;
        *:*)
            report_blocker 'a colon separates entries in PATH, so the uv tool bin cannot contain one' \
                'set UV_TOOL_BIN_DIR to a full path under HOME without a colon and rerun' ;;
    esac
    check_destination UV_TOOL_BIN_DIR "$bin"
    if [ "$modify_path" = yes ] && ! tool_bin_on_path; then
        check_startup_files
    fi
}

prepare_tool_dir() {
    if [ -n "$uv" ]; then
        read_uv_dir tool tool dir
        tools=$uv_path
    else
        tools=${UV_TOOL_DIR:-"$data/uv/tools"}
    fi
    check_destination UV_TOOL_DIR "$tools"
    check_destination UV_TOOL_DIR "$tools/openlinx"
}

check_install_destinations() {
    prepare_tool_path
    prepare_tool_dir
    if [ -n "$uv" ]; then
        read_uv_dir Python python dir
        python_dir=$uv_path
        read_uv_dir cache cache dir
        cache=$uv_path
    else
        python_dir=${UV_PYTHON_INSTALL_DIR:-$data/uv/python}
        case ${XDG_CACHE_HOME:-} in
            /*) cache=$XDG_CACHE_HOME/uv ;;
            *) cache=$HOME/.cache/uv ;;
        esac
        cache=${UV_CACHE_DIR:-$cache}
    fi
    check_destination UV_PYTHON_INSTALL_DIR "$python_dir"
    check_destination UV_CACHE_DIR "$cache"
    if [ -n "${UV_PYTHON_BIN_DIR:-}" ]; then
        check_destination UV_PYTHON_BIN_DIR "$UV_PYTHON_BIN_DIR"
    fi
}

prepare_bootstrap() {
    # XDG_DATA_HOME supplies the sibling bin directory when XDG_BIN_HOME is unset.
    case ${XDG_DATA_HOME:-} in
        /*) data=$XDG_DATA_HOME ;;
        *) data=$HOME/.local/share ;;
    esac
    while [ "$data" != "${data%/}" ]; do data=${data%/}; done
    user_bin=${XDG_BIN_HOME:-"${data%/*}/bin"}
    forced=${UV_INSTALL_DIR:-${CARGO_DIST_FORCE_INSTALL_DIR:-${UV_UNMANAGED_INSTALL:-}}}
    uv_prefix=$(absolute_path "${forced:-$user_bin}.")
    uv_prefix=${uv_prefix%.}
    uv_dir=$uv_prefix
    # Astral appends bin when the explicit prefix matches its Cargo home.
    if [ "$uv_prefix" = "${CARGO_HOME:-$profile/.cargo}" ]; then
        uv_dir=$uv_prefix/bin
    fi

    check_destination UV_INSTALL_DIR "$uv_dir"
    file_in_home "$uv_dir/uv" || report_blocker 'cannot safely install uv in the user profile' \
        'check the uv executable in the installation directory'
    # Only after the usual lookup, check where a download would replace an existing uv.
    if [ -f "$uv_dir/uv" ] && [ -x "$uv_dir/uv" ]; then
        uv=$uv_dir/uv
        return 0
    fi
    check_uv_installer_files
}

check_uv_installer_files() {
    file_in_home "$uv_dir/uvx" || report_blocker 'cannot safely install uvx in the user profile' \
        'check the uvx executable in the installation directory'
    config=$(absolute_path "${XDG_CONFIG_HOME:-$HOME/.config}.")
    config=${config%.}
    if [ -n "$uv" ] ||
        { [ -z "${UV_UNMANAGED_INSTALL:-}" ] && [ "${UV_DISABLE_UPDATE:-0}" != 1 ]; }; then
        check_destination XDG_CONFIG_HOME "$config/uv"
        # Astral redirects output to the receipt, following even a link to a startup file.
        receipt=$config/uv/uv-receipt.json
        receipt_hint='check uv/uv-receipt.json under XDG_CONFIG_HOME or ~/.config'
        if [ -L "$receipt" ]; then
            report_blocker 'cannot write the uv receipt because it is a symbolic link' \
                "$receipt_hint"
        elif ! file_in_home "$receipt"; then
            report_blocker 'cannot safely write the uv receipt within the user profile' \
                "$receipt_hint"
        fi
    fi
}

bootstrap_uv() {
    check_install_destinations
    step 'Install uv'
    installer=$(curl -fsSL "$UV_INSTALLER") && [ -n "$installer" ] ||
        install_failed 'uv installer download failed or was empty' "check access to $UV_INSTALLER"
    # Only the later update-shell step may edit the validated startup files.
    HOME="$profile" UV_INSTALL_DIR="$uv_prefix" XDG_CONFIG_HOME="$config" UV_NO_MODIFY_PATH=1 \
        sh -c "$installer" sh </dev/null ||
        install_failed 'uv installation failed' "check access to $uv_dir and $UV_INSTALLER"

    uv=$uv_dir/uv
    check_destination UV_INSTALL_DIR "$uv_dir"
    if [ ! -f "$uv" ] || [ ! -x "$uv" ] || ! file_in_home "$uv"; then
        install_failed 'cannot verify the installed uv executable' "check $uv"
    fi
}

check_uv_update() {
    update_hint="update uv to $MIN_UV_VERSION or newer with your package manager"
    # A linked executable can put the updater's sibling files in a different directory.
    if [ -L "$uv" ]; then
        report_blocker 'cannot update uv through a symbolic link' "$update_hint"
    fi
    uv_dir=${uv%/*}
    if [ ! -f "$uv" ] || [ ! -x "$uv" ] || ! file_in_home "$uv"; then
        inside_home "$uv_dir" ||
            report_blocker 'cannot update uv outside the user profile' "$update_hint"
        report_blocker 'updating uv requires a regular executable with no other hard links' \
            "$update_hint"
    fi
    check_uv_installer_files
    check_install_destinations
}

update_uv() {
    check_uv_update
    step 'Update uv'
    HOME="$profile" UV_INSTALL_DIR="$uv_dir" XDG_CONFIG_HOME="$config" UV_NO_MODIFY_PATH=1 \
        "$uv" self update </dev/null ||
        install_failed 'uv self update failed' "$update_hint"
    uv_supported || install_failed "uv is still older than $MIN_UV_VERSION" "$update_hint"
}

# Even offline, uv tool list runs each tool's Python with site hooks enabled.
# Read only OpenLinx metadata during a plan, without processing .pth files or sitecustomize.
tool_metadata() {
    "$tools/openlinx/bin/python" -I -B -S -c '
import sys
import sysconfig
from pathlib import Path

tool = Path(sys.argv[1]).resolve(strict=True)
lib = Path(sysconfig.get_path("purelib", scheme="venv", vars={"base": str(tool)}))
lib.resolve(strict=True).relative_to(tool)
if sys.argv[2] in ("version", "pin"):
    from importlib.metadata import distributions

    dist, = distributions(name="openlinx", path=[str(lib)])
if sys.argv[2] == "version":
    import tomllib

    with (tool / "uv-receipt.toml").open("rb") as stream:
        receipt = tomllib.load(stream)["tool"]
    if not any(item["name"] == "openlinx" for item in receipt["requirements"]):
        sys.exit(1)
    if not any(item["name"] == "linx" for item in receipt["entrypoints"]):
        sys.exit(1)
    print(dist.version)
else:
    (lib / "packaging").resolve(strict=True).relative_to(tool)
    sys.path.append(str(lib))
    from packaging.version import Version

    if sys.argv[2] == "pin":
        if Version(dist.version) != Version(sys.argv[3]):
            sys.exit(1)
        print(dist.version)
    else:
        print("keep" if Version(sys.argv[3]) >= Version(sys.argv[4]) else "install")
' "$tools/openlinx" "$@" 2>/dev/null
}

select_install() {
    previous=
    [ -d "$tools/openlinx" ] || return 0
    if [ "$dry_run" = yes ]; then
        previous=$(tool_metadata version) || previous=
    elif inventory=$("$uv" tool list --no-cache --offline --color never); then
        previous=$(printf '%s\n' "$inventory" | awk '
            $1 == "openlinx" && $2 ~ /^v[0-9][0-9A-Za-z.!+_-]*$/ { print substr($2, 2); exit }
        ')
    fi
    [ -z "$package" ] || return 0
    [ -n "$previous" ] || report_blocker 'cannot determine the installed OpenLinx version' \
        'check uv tool list or pass --package to explicitly reinstall'

    if [ "$previous" = "$OPENLINX_VERSION" ]; then
        action=keep
    else
        action=$(tool_metadata compare "$previous" "$OPENLINX_VERSION") || action=
    fi
    case "$action" in
        keep) selected=$previous ;;
        install) ;;
        *) report_blocker "cannot compare OpenLinx versions $previous and $OPENLINX_VERSION" \
            'check packaging in the uv tool environment or pass --package to explicitly reinstall' ;;
    esac
}

update_shell() {
    if update_output=$(HOME="$profile" UV_TOOL_BIN_DIR="$bin" "$uv" tool update-shell 2>&1); then
        printf '%s\n' "$update_output"
        return
    fi

    # uv reports an error when startup files already set PATH for future shells.
    prefix="error: The executable directory \`$bin\` is not in PATH, but the"
    for name in Bash Zsh Fish Ksh Csh; do
        if [ "$update_output" = "$prefix $name configuration files are already up-to-date" ]; then
            return 0
        fi
    done
    printf '%s\n' "$update_output" >&2
    fail 'PATH update failed' 'check your shell startup files'
}

step() {
    printf '==> %s\n' "$1"
}

profile=$(CDPATH='' cd -P "$HOME" && printf '%s.' "$PWD") ||
    report_blocker 'cannot resolve HOME' 'check your home directory'
profile=${profile%.}
if uv=$(find_uv); then
    uv=$(absolute_path "$uv")
else
    uv=
    prepare_bootstrap
fi

pin=
case "$package" in
    '') selected=$OPENLINX_VERSION ;;
    *.whl)
        # A preview can describe a wheel that has yet to be built.
        if [ "$dry_run" = no ]; then
            [ -f "$package" ] ||
                install_failed "wheel not found: $package" 'check the path supplied to --package'
            package=$(absolute_path "$package")
        fi
        filename=${package##*/}
        case "$filename" in openlinx-*-*.whl) ;; *) invalid_package ;; esac
        release=${filename#openlinx-}
        selected=${release%%-*} ;;
    *)
        # Restrict the input to one exact OpenLinx requirement. uv validates the version.
        LC_ALL=C PIN="$package" awk 'BEGIN {
            spec = tolower(ENVIRON["PIN"])
            if (!sub(/^[[:blank:]]*openlinx[[:blank:]]*==[[:blank:]]*/, "", spec)) exit 1
            exit (spec !~ /^v?[0-9][a-z0-9.!+_-]*[[:blank:]]*$/)
        }' || invalid_package
        pin=${package#*==} ;;
esac
if [ "$dry_run" = yes ]; then print_plan; fi
if [ -z "$uv" ]; then bootstrap_uv; fi
uv_supported || update_uv

check_install_destinations
step 'uv is ready'
select_install
if [ -n "$package" ]; then
    step 'Install OpenLinx'
    "$uv" tool install --python "$PYTHON_VERSION" --reinstall "$package" ||
        install_failed 'OpenLinx installation failed' "check the package and Python $PYTHON_VERSION"
    if [ -n "$pin" ]; then
        selected=$(tool_metadata pin "$pin") ||
            fail "cannot verify installed version for $package" "check $bin/linx"
    fi
elif [ "$action" = install ]; then
    step 'Install OpenLinx'
    "$uv" tool install --python "$PYTHON_VERSION" "openlinx==$OPENLINX_VERSION" ||
        install_failed 'OpenLinx installation failed' "check the package and Python $PYTHON_VERSION"
fi
step 'Check PATH'
if ! tool_bin_on_path; then
    if [ "$modify_path" = yes ]; then
        update_shell
    fi
    printf "export PATH=\"%s:\$PATH\"\n" "$(escape_for_quotes "$bin")"
fi
step 'Verify the CLI'
version=$("$bin/linx" --version) || fail 'linx --version failed' "check $bin/linx"
[ "$version" = "OpenLinx $selected" ] ||
    fail "expected OpenLinx $selected, got $version" "check $bin/linx"
printf '%s\n' "$version"
installed=${version#OpenLinx }
if [ "$previous" = "$installed" ]; then
    printf '%s\n' 'linx is already up to date'
elif [ -n "$previous" ]; then
    printf 'linx %s -> %s\n' "$previous" "$installed"
fi
step 'Run Doctor'
status=0
"$bin/linx" doctor --format table || status=10
offer_skills
exit "$status"
