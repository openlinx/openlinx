"""Recognise the version stamp in the Skill's bounded Markdown frontmatter."""

from __future__ import annotations

import re
from codecs import BOM_UTF8
from itertools import takewhile
from pathlib import Path
from typing import TYPE_CHECKING

from openlinx.naming import SKILL_NAME

if TYPE_CHECKING:
    from packaging.version import Version

SKILL_FILENAME = "SKILL.md"
_MAX_FRONTMATTER_BYTES = 4096
# Recognise the literal scalars a generated stamp can use. Escapes, aliases and
# nested collections require a YAML parser and are outside the stamp format.
_SCALAR = re.compile(r"""(?:"[^"\\\r]*"|'[^'\r]*'|[a-zA-Z0-9._+!\-]+)""")
# A plain block description may start with punctuation such as '('. YAML
# indicators can instead start a quoted value, collection or other construct.
_PLAIN_DESCRIPTION = re.compile(
    r"""
    (?![-?:](?:[ \t]|$))
    (?![ \t,\[\]{}#&*!|>'"%@`])
    (?:[^:\r\n]|:(?=[^ \t\r\n]))+
    """,
    re.VERBOSE,
)
_FIELD = re.compile(r"([a-zA-Z0-9_-]+)[ \t]*:(?:[ \t]+(.*))?")
_FLOW_FIELD = re.compile(rf"[ \t]*([a-zA-Z0-9_-]+)[ \t]*:[ \t]+({_SCALAR.pattern})[ \t]*(,|$)")


def read_stamp(folder: Path) -> Version | None:
    """Return the generated version if the complete stamp fits inside the read limit."""
    path = folder / SKILL_FILENAME
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as stream:
            prefix = stream.read(_MAX_FRONTMATTER_BYTES)
    except FileNotFoundError:
        return None

    # A closing delimiter cut off by the byte limit is not a complete line.
    if len(prefix) == _MAX_FRONTMATTER_BYTES and not prefix.endswith(b"\n"):
        prefix = prefix.rpartition(b"\n")[0]
    # Only physical Markdown lines delimit fields. YAML 1.2 keeps Unicode line
    # separators inside quoted scalars, even though str.splitlines splits them.
    lines = prefix.removeprefix(BOM_UTF8).replace(b"\r\n", b"\n").split(b"\n")
    if lines[0] != b"---" or b"---" not in lines[1:]:
        return None
    end = lines.index(b"---", 1)
    try:
        frontmatter = [line.decode("utf-8") for line in lines[1:end]]
    except UnicodeDecodeError:
        return None
    entries = _metadata(frontmatter)
    if entries.get("generator") != SKILL_NAME or "version" not in entries:
        return None
    from packaging.version import InvalidVersion, Version

    try:
        return Version(entries["version"])
    except InvalidVersion:
        return None


def _metadata(lines: list[str]) -> dict[str, str]:
    fields: dict[str, tuple[int, str]] = {}
    for index, line in enumerate(lines):
        if not line.strip(" \t") or line.startswith(" ") or line.startswith("#"):
            continue
        field = _FIELD.fullmatch(line)
        if field is None or field[1] in fields:
            return {}
        key, value = field[1], (field[2] or "").rstrip(" \t")
        # A multiline or otherwise ambiguous top-level value can include text
        # that looks like an unindented metadata field.
        plain_description = key == "description" and _PLAIN_DESCRIPTION.fullmatch(value)
        if key != "metadata" and _SCALAR.fullmatch(value) is None and not plain_description:
            return {}
        fields[key] = (index, value)
    if "metadata" not in fields:
        return {}
    index, value = fields["metadata"]
    if value.startswith("{") and value.endswith("}"):
        return _flow_entries(value[1:-1])
    if value:
        return {}
    block = [
        line
        for line in takewhile(
            lambda entry: entry.startswith((" ", "#")) or not entry, lines[index + 1 :]
        )
        if line.strip(" \t") and not line.lstrip(" ").startswith("#")
    ]
    if not block:
        return {}
    indent = len(block[0]) - len(block[0].lstrip(" "))
    return _entries([line for line in block if len(line) - len(line.lstrip(" ")) == indent])


def _flow_entries(text: str) -> dict[str, str]:
    # A comma inside a quoted scalar is part of that value.
    fields = []
    while text.strip(" \t"):
        match = _FLOW_FIELD.match(text)
        if match is None:
            return {}
        fields.append(f"{match[1]}: {match[2]}")
        text = text[match.end() :]
    return _entries(fields)


def _entries(lines: list[str]) -> dict[str, str]:
    entries = {}
    for line in lines:
        field = _FIELD.fullmatch(line.lstrip(" "))
        if field is None or field[1] in entries:
            return {}
        key, value = field[1], (field[2] or "").rstrip(" \t")
        # An unfinished scalar at this indentation makes subsequent lines
        # ambiguous, even when they look like direct generator and version keys.
        if _SCALAR.fullmatch(value) is None:
            return {}
        entries[key] = value[1:-1] if value.startswith(('"', "'")) else value
    return entries
