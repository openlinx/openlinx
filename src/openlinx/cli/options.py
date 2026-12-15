"""Define shared CLI options, callbacks and metadata."""

import inspect
import re
import typing
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import typer
from typer.core import TyperOption
from typer.models import OptionInfo

from openlinx.cli.click_compat import Command, Context, ParameterSource
from openlinx.crawl.setting_rules import as_rate
from openlinx.naming import DATA_DIR_NAME, GLOBAL_DATA_DIR, SETTINGS_FILE_NAME
from openlinx.output.codes import INVALID_SORT
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.writer import Format
from openlinx.query.sort import SortKey
from openlinx.store.records import LATEST
from openlinx.workspace.tables import SecretPolicy, SettingsTables


@dataclass(frozen=True, kw_only=True)
class OptionMeta:
    """Describe the option's settings, diagnostics and public metadata."""

    is_global: bool = False
    setting: str | None = None
    secret: SecretPolicy = False
    invalid_hint: str | None = None
    # An alias or recorded override can name a setting without binding to the settings file.
    diagnostic_key: str | None = None


GLOBAL = OptionMeta(is_global=True)
# The parameter every Command declares for --format; the wrapper and the runner read it.
FORMAT_PARAMETER = "output_format"

FormatOpt = Annotated[Format, typer.Option("--format", help="Output format."), GLOBAL]
WorkspaceOpt = Annotated[
    Path | None,
    typer.Option(
        "--workspace",
        # Symbolic, not the real home path, so the self-description is the same on every OS.
        help="The Workspace folder. Without it, the nearest folder upwards that holds "
        f"{DATA_DIR_NAME}/ or {SETTINGS_FILE_NAME}, else the global Workspace {GLOBAL_DATA_DIR}.",
    ),
    GLOBAL,
]
CrawlOpt = Annotated[
    str,
    typer.Option(
        "--crawl",
        help=f"The Crawl to read: {LATEST} (the Crawl that started last), a crawl id, "
        "or the path of a crawl file.",
    ),
    GLOBAL,
]
LimitOpt = Annotated[
    int, typer.Option("--limit", min=0, max=1000, help="The most items to print, from 0 to 1000.")
]
CursorOpt = Annotated[
    str | None, typer.Option("--cursor", help="The next_cursor of the previous page.")
]
FieldsOpt = Annotated[
    str | None, typer.Option("--fields", help="Comma-separated fields of each item.")
]
SortOpt = Annotated[
    list[str] | None,
    typer.Option(
        help="Sort columns in order. Comma-separated or repeated. Prefix - for descending."
    ),
]
_SORT_COLUMN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def validate_rate(rate: float | None) -> float | None:
    """Apply the shared rate rule to a parsed flag and preserve an omitted value."""
    try:
        return None if rate is None else as_rate(rate)
    except ValueError as refusal:
        raise typer.BadParameter(f"{rate}: {refusal}.") from None


def sort_keys(values: list[str] | None) -> tuple[SortKey, ...]:
    """Parse sort keys in flag order, leaving column validation to the Query Service."""
    keys = []
    for value in values or ():
        for part in value.split(","):
            token = part.strip()
            column = token.removeprefix("-")
            if not _SORT_COLUMN_NAME.fullmatch(column):
                raise OpenLinxError(
                    INVALID_SORT,
                    f"Malformed --sort key {token!r}.",
                    hint="Use comma-separated column names such as crawl_depth,-word_count.",
                )
            keys.append(SortKey(column, descending=token.startswith("-")))
    return tuple(keys)


def option_meta(callback: Callable[..., Any], name: str) -> OptionMeta:
    metadata = _annotated(callback, name)
    return next((item for item in metadata if isinstance(item, OptionMeta)), OptionMeta())


def option_names(callback: Callable[..., Any], name: str) -> tuple[str, ...]:
    """The names a parameter's typer.Option declares, such as ("--api-key", "-k")."""
    info = next((item for item in _annotated(callback, name) if isinstance(item, OptionInfo)), None)
    return () if info is None else tuple(info.param_decls or ())


def _annotated(callback: Callable[..., Any], name: str) -> tuple[Any, ...]:
    # Click keeps no trace of extra Annotated metadata; the Command's own hints still have it.
    hints = typing.get_type_hints(inspect.unwrap(callback), include_extras=True)
    return tuple(getattr(hints.get(name), "__metadata__", ()))


def options_with_meta(command: Command) -> Iterator[tuple[TyperOption, OptionMeta]]:
    for param in command.params:
        if isinstance(param, TyperOption) and command.callback is not None:
            yield param, option_meta(command.callback, str(param.name))


def is_secret_option(extra: OptionMeta, tables: SettingsTables) -> bool:
    # An option mapped to a setting inherits it; check_command refuses an option with both.
    return bool(_secret_policy(extra, tables))


def _secret_policy(extra: OptionMeta, tables: SettingsTables) -> SecretPolicy:
    return extra.secret if extra.setting is None else tables.secret_policy(extra.setting)


def secret_flags(command: Command, tables: SettingsTables) -> dict[str, SecretPolicy]:
    """Carry the same declarations used by the public boolean indicator to the service."""
    return {
        name: policy
        for param, extra in options_with_meta(command)
        if (policy := _secret_policy(extra, tables))
        for name in param.opts
    }


def option_arities(command: Command) -> dict[str, int]:
    """Record how many argv values each declared option consumes, including toggles."""
    return {
        name: 0 if param.is_flag or param.count else param.nargs
        for param in command.params
        if isinstance(param, TyperOption)
        for name in (*param.opts, *param.secondary_opts)
    }


def setting_flags(ctx: Context) -> dict[str, dict[str, Any]]:
    """The settings given as flags on the command line, by table; they beat the settings file."""
    flags: dict[str, dict[str, Any]] = {}
    for param, extra in options_with_meta(ctx.command):
        name = str(param.name)
        if (
            extra.setting is None
            or ctx.get_parameter_source(name) is not ParameterSource.COMMANDLINE
        ):
            continue
        table, _, key = extra.setting.partition(".")
        flags.setdefault(table, {})[key] = ctx.params[name]
    return flags
