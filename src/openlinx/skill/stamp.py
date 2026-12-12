"""Recognise the version stamp in the Skill's bounded Markdown frontmatter."""

from __future__ import annotations

import re
from codecs import BOM_UTF8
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
_PLAIN_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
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
# A stray CR can hide a YAML field inside a physical Markdown comment line.
_UNSUPPORTED_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x84\x86-\x9f\ufffe\uffff]")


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
    fields: dict[str, str] = {}
    block: list[str] = []
    in_metadata_block = False
    for line in lines:
        if _UNSUPPORTED_CONTROLS.search(line):
            return {}
        if not line.strip(" \t") or line.lstrip(" ").startswith("#"):
            continue
        if line.startswith(" "):
            if not in_metadata_block:
                return {}
            block.append(line)
            continue
        field = _FIELD.fullmatch(line)
        if field is None or field[1] in fields:
            return {}
        key, value = field[1], (field[2] or "").rstrip(" \t")
        plain_description = key == "description" and _PLAIN_DESCRIPTION.fullmatch(value)
        if key != "metadata" and _SCALAR.fullmatch(value) is None and not plain_description:
            return {}
        fields[key] = value
        in_metadata_block = key == "metadata" and not value
    value = fields.get("metadata", "")
    if value.startswith("{") and value.endswith("}"):
        return _flow_entries(value[1:-1])
    if not block:
        return {}
    indent = len(block[0]) - len(block[0].lstrip(" "))
    # A deeper line can continue the preceding scalar and change who owns this Skill.
    if any(len(line) - len(line.lstrip(" ")) != indent for line in block):
        return {}
    return _entries([line[indent:] for line in block])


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
        field = _FIELD.fullmatch(line)
        if field is None or field[1] in entries:
            return {}
        key, value = field[1], (field[2] or "").rstrip(" \t")
        # An unfinished scalar at this indentation makes subsequent lines
        # ambiguous, even when they look like direct generator and version keys.
        if _SCALAR.fullmatch(value) is None:
            return {}
        quoted = value.startswith(('"', "'"))
        # Older plain versions such as 0.0.1 are strings. A YAML number can also
        # be a valid PEP 440 version, so reject it before passing it to Version.
        if key == "version" and not quoted and _PLAIN_NUMBER.fullmatch(value):
            return {}
        entries[key] = value[1:-1] if quoted else value
    return entries
