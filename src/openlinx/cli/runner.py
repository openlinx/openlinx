"""Run the CLI app and turn failures into diagnostics."""

import sys
import traceback
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import typer
from typer.core import TyperCommand, TyperGroup, TyperOption

from openlinx.cli.click_compat import Command, MissingParameter, NoSuchOption, Parameter
from openlinx.cli.click_compat import Context as ClickContext
from openlinx.cli.click_compat import UsageError as ClickUsageError
from openlinx.cli.meta import formats_hint, meta_of
from openlinx.cli.options import FORMAT_PARAMETER, OptionMeta, options_with_meta
from openlinx.clock import Clock, SystemClock
from openlinx.naming import COMMAND_NAME, PRODUCT_NAME, invoked_command
from openlinx.output.codes import (
    INTERNAL_ERROR,
    INTERRUPTED,
    INVALID_VALUE,
    OVERRIDE_NOT_ALLOWED,
    USAGE_ERROR,
    ExitCode,
)
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import CliReporter, Reporter
from openlinx.output.writer import Document, Output, Rows
from openlinx.query.sql import SQL_LIMIT_HINT, SQL_TIMEOUT_HINT
from openlinx.workspace.tables import SettingsTables

if TYPE_CHECKING:
    from openlinx.services.detach import DetachedChild


_PAGE_QUERY_COMMANDS = frozenset({"page", "summary"})


@dataclass(frozen=True, kw_only=True)
class Invocation:
    output: Output
    reporter: Reporter
    settings_tables: SettingsTables
    clock: Clock = field(default_factory=SystemClock)
    # The command line after the program name, which a Crawl records.
    argv: tuple[str, ...] = ()
    # The console script that ran, which the usage line names and a Crawl records first.
    command: str = COMMAND_NAME
    background: "DetachedChild | None" = None


def utf8_help_option(option: TyperOption | None) -> TyperOption | None:
    """Keep Typer's generated help option and use the CLI's binary writer."""
    if option is not None:
        option.callback = _write_help
    return option


def _write_help(ctx: ClickContext, _param: Parameter, value: bool) -> None:
    if value and not ctx.resilient_parsing:
        invocation: Invocation = ctx.obj
        # Flush while Click can still handle a closed output pipe.
        invocation.output.text(ctx.get_help() + "\n", flush=True)
        ctx.exit()


class OpenLinxCommand(TyperCommand):
    def __init__(self, name: str | None, **kwargs: Any) -> None:
        super().__init__(name, **kwargs)
        meta = meta_of(self.callback) if self.callback is not None else None
        if meta is not None:
            for param in self.params:
                if isinstance(param, TyperOption) and param.name == FORMAT_PARAMETER:
                    # The parser knows every format. Help lists the choices of this Command.
                    param.metavar = f"<{'|'.join(meta.formats)}>"

    def get_help_option(self, ctx: ClickContext) -> TyperOption | None:
        return utf8_help_option(super().get_help_option(ctx))

    def invoke(self, ctx: ClickContext) -> Any:
        # This runs only after Click selects and parses a leaf Command.
        meta = meta_of(self.callback) if self.callback is not None else None
        invocation: Invocation = ctx.obj
        if (
            invocation.background is None
            and meta is not None
            and meta.name not in {"skill install", "doctor"}
        ):
            from openlinx.skill.notice import outdated_skill_notice

            try:
                notice = outdated_skill_notice(Path.cwd(), Path.home())
            except (OSError, RuntimeError):
                # A missing current directory or home must not block a Command.
                notice = None
            if notice is not None:
                invocation.output.diagnostic(notice)
        return super().invoke(ctx)


class OpenLinxGroup(TyperGroup):
    # Set by build_app on a subclass per app, so tests never share a registry.
    settings_tables: SettingsTables

    def get_help_option(self, ctx: ClickContext) -> TyperOption | None:
        return utf8_help_option(super().get_help_option(ctx))

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        background: "DetachedChild | None" = None,
        clock: Clock | None = None,
        **extra: Any,
    ) -> NoReturn:
        # Not no_args_is_help: from Click 8.2 on it raises a usage error, which exits 2.
        args = list(sys.argv[1:] if args is None else args) or ["--help"]
        command = next(iter(args[1:] if args[0] == "--" else args), None)
        # Click's own guess from argv[0] reads "python -m openlinx" or "openlinx.EXE".
        prog_name = invoked_command(sys.argv[0]) if prog_name is None else prog_name
        # The one place the process streams are read; openlinx.output only takes them.
        output = Output(sys.stdout.buffer, sys.stderr.buffer)  # noqa: TID251
        command_clock = clock if clock is not None else SystemClock()
        try:
            _check_global_flags_follow_the_command(args, _global_flags(self))
            returned = super().main(
                args,
                prog_name,
                complete_var,
                standalone_mode=False,
                windows_expand_args=windows_expand_args,
                obj=Invocation(
                    output=output,
                    reporter=CliReporter(output, command_clock),
                    settings_tables=self.settings_tables,
                    clock=command_clock,
                    argv=tuple(args),
                    command=prog_name,
                    background=background,
                ),
                **extra,
            )
            # A Command returns its result; --help and --version end in an Exit, whose code
            # returns. Rows are made while they are written, so their errors land here too.
            if isinstance(returned, Document):
                output.document(returned)
                if returned.notice is not None:
                    output.diagnostic(returned.notice)
                if returned.error is not None:
                    raise returned.error
                returned = ExitCode.OK
            elif isinstance(returned, Rows):
                output.rows(returned)
                returned = ExitCode.OK
            elif (command == "sql" or command in _PAGE_QUERY_COMMANDS) and (
                returned == ExitCode.INTERRUPTED
            ):
                # Typer can catch Ctrl+C during parsing, before invoke gets a context.
                raise _interrupted(command)
        except ClickUsageError as error:
            # MissingParameter is a BadParameter subclass that reports a usage error.
            if isinstance(error, typer.BadParameter) and not isinstance(error, MissingParameter):
                failure = _invalid_value(error, command)
            elif (
                command == "resume"
                and isinstance(error, NoSuchOption)
                and (option := _option_by_flag(self.commands["crawl"], error.option_name))
                is not None
            ):
                key = option.diagnostic_key or option.setting
                failure = OpenLinxError(
                    OVERRIDE_NOT_ALLOWED,
                    f"{error.option_name} cannot be changed on resume.",
                    details={"key": key} if key is not None else None,
                )
            else:
                failure = OpenLinxError(
                    USAGE_ERROR, error.format_message(), hint=_usage_hint(error, command)
                )
            output.diagnostic(failure.diagnostic)
            sys.exit(ExitCode.USAGE)
        except OpenLinxError as error:
            diagnostic = error.diagnostic
            if command is not None and command in _PAGE_QUERY_COMMANDS and diagnostic.hint is None:
                diagnostic = replace(diagnostic, hint=_command_help_hint(command))
            output.diagnostic(diagnostic)
            sys.exit(error.exit_code)
        except (KeyboardInterrupt, typer.Abort):
            # Rows stream after invoke, so Ctrl+C can land here; Click's prompts raise Abort.
            interrupted = _interrupted(command)
            output.diagnostic(interrupted.diagnostic)
            sys.exit(interrupted.exit_code)
        except Exception:
            internal = _internal_error()
            output.diagnostic(internal.diagnostic)
            sys.exit(internal.exit_code)
        sys.exit(returned)

    def resolve_command(
        self, ctx: ClickContext, args: list[str]
    ) -> tuple[str | None, Command | None, list[str]]:
        resolved = super().resolve_command(ctx, args)
        invocation = ctx.obj
        if (
            isinstance(invocation, Invocation)
            and invocation.background is not None
            and resolved[0] != invocation.background.leaf
        ):
            raise RuntimeError("The background Crawl handover does not match the Command.")
        return resolved

    def invoke(self, ctx: ClickContext) -> Any:
        # Typer turns KeyboardInterrupt into Exit(130), which comes back as a bare exit code.
        try:
            return super().invoke(ctx)
        except KeyboardInterrupt as error:
            raise typer.Abort() from error


def commands_by_path(
    group: TyperGroup, *, include_hidden: bool = False, prefix: str = ""
) -> Iterator[tuple[str, Command]]:
    """Find leaf Commands by full path, including hidden ones when checking their options."""
    for name, command in group.commands.items():
        if command.hidden and not include_hidden:
            continue
        path = f"{prefix}{name}"
        if isinstance(command, TyperGroup):
            yield from commands_by_path(command, include_hidden=include_hidden, prefix=f"{path} ")
        else:
            yield path, command


def _global_flags(group: TyperGroup) -> set[str]:
    return {
        opt
        for _, command in commands_by_path(group, include_hidden=True)
        for param, extra in options_with_meta(command)
        if extra.is_global
        for opt in param.opts
    }


def _check_global_flags_follow_the_command(args: Sequence[str], global_flags: set[str]) -> None:
    for arg in args:
        if not arg.startswith("-") or arg == "--":
            return
        flag = arg.partition("=")[0]
        if flag in global_flags:
            raise option_before_the_command(flag, "<Command>")


def option_before_the_command(flag: str, command: str) -> OpenLinxError:
    # Click's unknown-option error does not tell an agent where the flag belongs.
    return OpenLinxError(
        USAGE_ERROR,
        f"{flag} is given before the Command name.",
        hint=f"Put {flag} after the Command name: {COMMAND_NAME} {command} {flag} ...",
    )


def _interrupted(command: str | None) -> OpenLinxError:
    hint = "Run the SQL query again when ready." if command == "sql" else None
    if command in _PAGE_QUERY_COMMANDS:
        hint = f"Run {COMMAND_NAME} {command} again when ready."
    return OpenLinxError(INTERRUPTED, "Stopped with Ctrl+C.", hint=hint)


def _internal_error() -> OpenLinxError:
    return OpenLinxError(
        INTERNAL_ERROR,
        f"An unexpected failure stopped the Command. This is a bug in {PRODUCT_NAME}.",
        hint="Report it with details.traceback.",
        details={"traceback": traceback.format_exc()},
    )


def _invalid_value(error: typer.BadParameter, command: str | None) -> OpenLinxError:
    extra = _option_of_error(error)
    if extra is not None and extra.diagnostic_key is not None:
        # Click's conversion error can contain the supplied token verbatim.
        return OpenLinxError(
            INVALID_VALUE,
            f"Invalid value for {extra.diagnostic_key}.",
            hint=_command_help_hint(command) if command is not None else None,
            details={"key": extra.diagnostic_key},
        )
    # The shape of a value refused when given to a service: its setting's key.
    details: dict[str, Any] = (
        {} if extra is None or extra.setting is None else {"key": extra.setting}
    )
    if error.param is not None and error.param.name == FORMAT_PARAMETER and error.ctx is not None:
        callback = error.ctx.command.callback
        meta = meta_of(callback) if callback is not None else None
        if meta is not None:
            # The parser's message would list all formats, including ones this Command refuses.
            details["accepted"] = list(meta.formats)
            return OpenLinxError(
                INVALID_VALUE, "Unknown --format value.", hint=formats_hint(meta), details=details
            )
    option_hint = extra.invalid_hint if extra is not None else None
    return OpenLinxError(
        INVALID_VALUE,
        error.format_message(),
        hint=option_hint or _usage_hint(error, command),
        details=details,
    )


def _command_help_hint(command: str) -> str:
    return f"Run {COMMAND_NAME} {command} --help to check the arguments and option syntax."


def _usage_hint(error: ClickUsageError, command: str | None) -> str | None:
    # Click omits the context when a token is missing its option value.
    command = error.ctx.command.name if error.ctx is not None else command
    if command is not None and (command == "pages" or command in _PAGE_QUERY_COMMANDS):
        return _command_help_hint(command)
    if command != "sql":
        return None
    if isinstance(error, typer.BadParameter) and error.param is not None:
        if error.param.name == "limit":
            return SQL_LIMIT_HINT
        if error.param.name == "timeout":
            return SQL_TIMEOUT_HINT
    return f"Run {COMMAND_NAME} sql --help to check the query and option syntax."


def _option_of_error(error: typer.BadParameter) -> OptionMeta | None:
    if error.param is None or error.ctx is None:
        return None
    return next(
        (
            extra
            for param, extra in options_with_meta(error.ctx.command)
            if param.name == error.param.name
        ),
        None,
    )


def _option_by_flag(command: Command, flag: str) -> OptionMeta | None:
    return next(
        (
            extra
            for param, extra in options_with_meta(command)
            if flag in (*param.opts, *param.secondary_opts)
        ),
        None,
    )
