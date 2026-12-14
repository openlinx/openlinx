"""Resolve settings from registered tables, the settings file and flag overrides."""

import difflib
import re
import sys
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from stat import S_ISREG
from typing import Any

from pydantic import AfterValidator, BaseModel, TypeAdapter, ValidationError, create_model
from pydantic.fields import FieldInfo
from pydantic_core import PydanticCustomError
from pydantic_settings import (
    BaseSettings,
    InitSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import INVALID_VALUE, SETTINGS_INVALID
from openlinx.output.diagnostics import OpenLinxError
from openlinx.workspace.discovery import Workspace
from openlinx.workspace.tables import (
    NonNegativeUnboundedInteger,
    SettingsTables,
    Table,
    keyed_entry,
)
from openlinx.workspace.toml_order import (
    Key,
    decimal_digits,
    declarations,
    file_positions,
    format_toml_key,
    oversized_decimals,
    replace_literals,
)

# Bound recovery even for literals that are not in a field with its own digit limit.
_DECIMAL_RECOVERY_LIMIT = 4300


@dataclass(frozen=True)
class NonNegativeDecimalDigits:
    """Cap the decimal digits of a setting already constrained to non-negative integers."""

    maximum: int

    def __call__(self, value: int) -> int:
        if value >= 10**self.maximum:
            raise PydanticCustomError(
                "decimal_digits", f"Must contain at most {self.maximum} decimal digits."
            )
        return value


@dataclass(frozen=True)
class Settings:
    root: BaseSettings

    def table[M: BaseModel](self, model: type[M]) -> M:
        for value in vars(self.root).values():
            if isinstance(value, model):
                return value
        raise TypeError(
            f"the settings table {model.__name__} is not registered: register it in "
            "openlinx.services.settings.default_tables(), or an extra table in "
            "AppExtra.settings_tables"
        )


@dataclass(frozen=True, kw_only=True)
class _FileProblem:
    key: Key
    source_key: Key
    message: str
    suggestion: Key | None = None


@dataclass(frozen=True)
class _UnrestoredInteger:
    source_key: Key
    may_override: bool


def _needs_original_integer(
    integer: _UnrestoredInteger,
    canonical_roots: Mapping[str, str],
    overrides: Mapping[str, Any],
) -> bool:
    if not integer.may_override:
        return True
    root, name = integer.source_key
    override = overrides.get(canonical_roots.get(str(root), ""))
    return not isinstance(override, Mapping) or name not in override


def load_settings(
    workspace: Workspace,
    tables: SettingsTables,
    flags: Mapping[str, Mapping[str, Any]] | None = None,
) -> Settings:
    fields: dict[str, Any] = {
        name: (table, {} if keyed_entry(table) is not None else table())
        for name, table in tables.items()
    }
    settings_file = workspace.settings_file
    try:
        # Validate and order diagnostics from the same bytes even if the file is replaced.
        source = _read_settings_source(settings_file)
        file_values, positions, unrecovered = _read_toml(source, fields, settings_file)
    except UnicodeDecodeError as error:
        problem: dict[str, Any] = {"key": None, "message": "The file is not UTF-8.", "line": None}
        raise _invalid(settings_file, "is not UTF-8", [problem]) from error
    except tomllib.TOMLDecodeError as error:
        problem = {"key": None, "message": str(error), "line": _line(error)}
        raise _invalid(settings_file, "is not valid TOML", [problem]) from error
    root_model = _settings_model(fields, file_values)
    # Use the same root keys when validating the overrides and attributing an error.
    overrides = InitSettingsSource(root_model, dict(flags))() if flags else {}
    source_roots = InitSettingsSource(root_model, {key: key for key in file_values})()
    problems = _conflicting_file_tables(file_values, source_roots, fields)
    canonical_roots = {original: canonical for canonical, original in source_roots.items()}
    if unrecovered and overrides:
        # A proven valid integer needs no exact conversion if the caller replaces it.
        unrecovered = tuple(
            integer
            for integer in unrecovered
            if _needs_original_integer(integer, canonical_roots, overrides)
        )

    # Validate the file before a flag can replace an invalid value or an entire table.
    validation_error: ValidationError | None = None
    try:
        file_settings = Settings(root_model())
    except ValidationError as error:
        validation_error = error
    else:
        if not problems and not unrecovered:
            if not overrides:
                return file_settings
            try:
                return Settings(_settings_model(fields, overrides, file_values)())
            except ValidationError as error:
                refused = refused_given_value(error, overrides)
                if refused is not None:
                    raise refused from error
                validation_error = error

    if overrides:
        # A refused explicit value still comes first, even when the file is invalid.
        try:
            _settings_model(fields, overrides)()
        except ValidationError as error:
            refused = refused_given_value(error, overrides)
            if refused is None:
                raise RuntimeError("Could not attribute a refused explicit setting") from error
            raise refused from error

    if validation_error is not None:
        problems.extend(_validation_problems(validation_error, root_model, source_roots))
    if unrecovered:
        diagnosed = tuple(problem.source_key for problem in problems)
        problems.extend(
            _FileProblem(
                key=_source_path(integer.source_key, canonical_roots),
                source_key=integer.source_key,
                message="The decimal integer exceeds this Python process's conversion limit.",
            )
            for integer in unrecovered
            if not any(integer.source_key[: len(location)] == location for location in diagnosed)
        )
    if len(problems) > 1:
        if positions is None:
            positions = file_positions(declarations(source))
        problems.sort(key=lambda problem: _position(problem.source_key, positions))
    raise _invalid(
        settings_file,
        "is invalid",
        [{"key": format_toml_key(problem.key), "message": problem.message} for problem in problems],
        hint=_file_hint(problems),
    ) from validation_error


def _read_settings_source(path: Path) -> str:
    # Path.is_file() can suppress access errors. Only a missing file permits defaults.
    try:
        try:
            mode = path.stat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            return ""
        if not S_ISREG(mode):
            raise _invalid(path, "is not a file", [{"key": None, "message": "Not a file."}])
        data = path.read_bytes()
    except OSError as error:
        problem = {"key": None, "message": error.strerror or "Cannot read the file."}
        raise _invalid(path, "could not be read", [problem]) from error
    return data.decode("utf-8")


def _conflicting_file_tables(
    file_values: dict[str, Any],
    source_roots: Mapping[str, str],
    fields: Mapping[str, tuple[Table, Any]],
) -> list[_FileProblem]:
    selected = {
        name.lower(): (name, original) for name, original in source_roots.items() if name in fields
    }
    problems: list[_FileProblem] = []
    for spelling, value in file_values.items():
        match = selected.get(spelling.lower())
        if match is None or spelling == match[1]:
            continue
        name, first = match
        key = (spelling,)
        message = f"Settings tables [{first}] and [{spelling}] differ only in letter case."
        problems.append(_FileProblem(key=key, source_key=key, message=message))
        # The settings source would discard this table. Report its own bad keys too.
        table = fields[name][0]
        try:
            TypeAdapter(table).validate_python(value)
        except ValidationError as error:
            problems.extend(_validation_problems(error, table, {}, prefix=key))
    return problems


def _validation_problems(
    error: ValidationError,
    model: Table,
    source_roots: Mapping[str, str],
    *,
    prefix: Key = (),
) -> Iterator[_FileProblem]:
    for detail in error.errors(include_input=False):
        location = detail["loc"]
        key = (*prefix, *location)
        match = _closest_field(location, model) if detail["type"] == "extra_forbidden" else None
        yield _FileProblem(
            key=key,
            source_key=_source_path(key, source_roots),
            message=detail["msg"],
            suggestion=(*key[:-1], match) if match is not None else None,
        )


def _parse_toml(source: str, path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(source)
    except RecursionError as error:
        # tomllib recurses through containers and supplies no source position in this case.
        problem = {"key": None, "message": "The TOML document is nested too deeply.", "line": None}
        raise _invalid(path, "has excessive TOML nesting", [problem]) from error


def _read_toml(
    source: str, fields: Mapping[str, tuple[Table, Any]], path: Path
) -> tuple[dict[str, Any], dict[Key, int] | None, tuple[_UnrestoredInteger, ...]]:
    try:
        return _parse_toml(source, path), None, ()
    except tomllib.TOMLDecodeError:
        raise
    except ValueError:
        recovered = _recover_decimal_overflow(source, fields, path)
        if recovered is None:
            raise
        return recovered


def _recover_decimal_overflow(
    source: str, fields: Mapping[str, tuple[Table, Any]], path: Path
) -> tuple[dict[str, Any], dict[Key, int], tuple[_UnrestoredInteger, ...]] | None:
    # Check syntax with neutral values before walking declarations. The walker assumes valid
    # TOML, while a conversion error can stop tomllib before it reaches malformed syntax.
    overflows = {
        literal.start(): literal
        for literal in oversized_decimals(source, sys.get_int_max_str_digits())
    }
    if not overflows:
        return None
    probe = replace_literals(source, ((literal, "0") for literal in overflows.values()))
    try:
        decoded = _parse_toml(probe, path)
    except tomllib.TOMLDecodeError:
        raise
    except ValueError:
        return None

    # Restore each confirmed integer in the parsed document. Keeping the original shape lets
    # the same model reject unknown keys and wrong types, including integers inside collections.
    located = list(declarations(probe))
    unrecovered: list[_UnrestoredInteger] = []
    for key, token in located:
        if token is None or (literal := overflows.pop(token.start(), None)) is None:
            continue
        field = _decimal_field(key, fields)
        metadata = () if field is None else field.metadata
        limit = next(
            (
                validator.func.maximum
                for validator in metadata
                if isinstance(validator, AfterValidator)
                and isinstance(validator.func, NonNegativeDecimalDigits)
            ),
            None,
        )
        maximum = _DECIMAL_RECOVERY_LIMIT if limit is None else limit
        if decimal_digits(literal[0]) <= maximum:
            number = int(Decimal(literal[0]))
        elif limit is not None:
            number = -1 if literal[0].startswith("-") else 10**limit
        else:
            # Keep the sign and large magnitude so the model can still check its bounds.
            negative = literal[0].startswith("-")
            number = -(10**maximum) if negative else 10**maximum
            may_override = (
                not negative
                and len(key) == 2
                and any(isinstance(marker, NonNegativeUnboundedInteger) for marker in metadata)
            )
            unrecovered.append(_UnrestoredInteger(key, may_override))
        container: Any = decoded
        for part in key[:-1]:
            container = container[part]
        container[key[-1]] = number
    if overflows:
        return None
    return decoded, file_positions(located), tuple(unrecovered)


def _decimal_field(key: Key, fields: Mapping[str, tuple[Table, Any]]) -> FieldInfo | None:
    root, *children = key
    if not isinstance(root, str) or root.lower() not in fields:
        return None
    # The settings source normalizes the root name. Subtables use their declared aliases.
    model: object = fields[root.lower()][0]
    field: FieldInfo | None = None
    for name in children:
        if (
            not isinstance(name, str)
            or not isinstance(model, type)
            or not issubclass(model, BaseModel)
        ):
            return None
        field = _toml_fields(model).get(name)
        if field is None:
            return None
        model = field.annotation
    return field


def refused_given_value(
    error: ValidationError, given: Mapping[str, Mapping[str, Any]], table: str | None = None
) -> OpenLinxError | None:
    """invalid_value for the first error at a key the caller gave, or None when the file's
    values alone are refused: the call's own input is checked first, as Click checks flags
    (023-fix-code-audit D9). `table` names the table of an error from one table's model."""
    keys, tables = _given_paths(given)
    for problem in error.errors():
        located: Key = problem["loc"]
        if table is not None:
            located = (table, *located)
        # Match a list item to its setting without flattening literal dots in key parts.
        prefixes = (located[:size] for size in range(len(located), 0, -1))
        path = next((prefix for prefix in prefixes if prefix in keys), None)
        if path is None and located in tables:
            path = located
        if path is not None:
            key = format_toml_key(path)
            # pydantic words a validator's ValueError as "Value error, <its text>".
            reason = problem["msg"].removeprefix("Value error, ")
            return OpenLinxError(
                INVALID_VALUE,
                f"Invalid value for {key}: {reason}.",
                hint=f"Change the value given for {key}; {COMMAND_NAME} commands lists the "
                "type and bounds of each option that gives a setting.",
                details={"key": key},
            )
    return None


def _given_paths(given: Mapping[str, Any], prefix: Key = ()) -> tuple[set[Key], set[Key]]:
    # Empty tables have no leaf keys; keep their paths for exact table-error attribution.
    keys: set[Key] = set()
    tables: set[Key] = set()
    for name, value in given.items():
        key = (*prefix, name)
        if isinstance(value, Mapping):
            tables.add(key)
            child_keys, child_tables = _given_paths(value, key)
            keys.update(child_keys)
            tables.update(child_tables)
        else:
            keys.add(key)
    return keys, tables


def _invalid(
    settings_file: Path, what: str, errors: list[dict[str, Any]], hint: str | None = None
) -> OpenLinxError:
    return OpenLinxError(
        SETTINGS_INVALID,
        f"The settings file {settings_file} {what}.",
        hint=hint,
        details={"file": str(settings_file), "errors": errors},
    )


def _source_path(key: Key, roots: Mapping[str, str]) -> Key:
    if key and isinstance(key[0], str):
        return (roots.get(key[0], key[0]), *key[1:])
    return key


def _position(key: Key, positions: Mapping[Key, int]) -> int:
    # Validators can report a child of a value assigned as a whole.
    while key and key not in positions:
        key = key[:-1]
    return positions.get(key, len(positions))


def _line(error: tomllib.TOMLDecodeError) -> int | None:
    # Python 3.14 added lineno; 3.12 and 3.13 only put it in the message.
    lineno: int | None = getattr(error, "lineno", None)
    if lineno is not None:
        return lineno
    match = re.search(r"at line (\d+)", str(error))
    return int(match.group(1)) if match else None


def _file_hint(problems: list[_FileProblem]) -> str | None:
    hints = []
    for problem in problems:
        if problem.suggestion is None:
            continue
        replacement = format_toml_key(problem.suggestion)
        if len(problems) == 1:
            return f"Did you mean {replacement}?"
        hints.append(f"For {format_toml_key(problem.key)}, did you mean {replacement}?")
    return " ".join(hints) or None


def _closest_field(path: Key, root_model: Table) -> str | None:
    *parents, unknown = path
    model: Any = root_model
    for part in parents:
        # A keyed table's part is an entry's name: the next level is the entry model.
        entry = keyed_entry(model)
        model = entry if entry is not None else _toml_fields(model)[str(part)].annotation
    matches = difflib.get_close_matches(str(unknown), list(_toml_fields(model)), n=1)
    return matches[0] if matches else None


def _toml_fields(model: type[BaseModel]) -> dict[str, FieldInfo]:
    return {field.alias or key: field for key, field in model.model_fields.items()}


def _settings_model(fields: dict[str, Any], *layers: dict[str, Any]) -> type[BaseSettings]:
    """Build a root model with explicit sources in descending priority."""

    class Root(BaseSettings):
        model_config = SettingsConfigDict(extra="forbid")

        @classmethod
        def settings_customise_sources(
            cls,
            settings_cls: type[BaseSettings],
            init_settings: PydanticBaseSettingsSource,
            env_settings: PydanticBaseSettingsSource,
            dotenv_settings: PydanticBaseSettingsSource,
            file_secret_settings: PydanticBaseSettingsSource,
        ) -> tuple[PydanticBaseSettingsSource, ...]:
            # Caller keys belong to these sources so BaseSettings cannot use them as options.
            return tuple(InitSettingsSource(settings_cls, layer) for layer in layers)

    return create_model("OpenLinxSettings", __base__=Root, **fields)
