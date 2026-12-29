"""Lay out the root help guide for the first Crawl."""

from textwrap import fill
from typing import Literal

from openlinx import __version__
from openlinx.naming import PRODUCT_NAME

GuideStyle = Literal["compact", "plain", "mono", "colour"]

_NAME = (
    " █████╗  ██████╗  ██████╗ ███╗ ██╗ ██╗     ████╗ ███╗ ██╗ ██╗  ██╗",
    "██╔══██╗ ██╔══██╗ ██╔═══╝ ████╗██║ ██║     ╚██╔╝ ████╗██║ ╚██╗██╔╝",
    "██║  ██║ ██████╔╝ █████╗  ██╔████║ ██║      ██║  ██╔████║  ╚███╔╝",
    "██║  ██║ ██╔═══╝  ██╔══╝  ██║╚███║ ██║      ██║  ██║╚███║  ██╔██╗",
    "╚█████╔╝ ██║      ██████╗ ██║ ╚██║ ██████╗ ████╗ ██║ ╚██║ ██╔╝╚██╗",
    " ╚════╝  ╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚═══╝ ╚═╝  ╚═╝ ╚═╝  ╚═╝",
)
_YELLOW_TO_AMBER = (227, 226, 220, 220, 214, 208)
_GROUPS = (
    ("Crawl", "crawl status resume stop"),
    ("Review", "summary issues pages page http-rechecks"),
    ("Inspect", "rules schema sql commands"),
    ("Setup", "init doctor skill"),
)
GUIDE_COMMANDS = frozenset(name for _, names in _GROUPS for name in names.split())
_PURPOSE = "Crawl a website and find SEO issues."


def _header(style: GuideStyle) -> str:
    if style in ("compact", "plain"):
        return f"{PRODUCT_NAME} {__version__}\n{_PURPOSE}"
    name = "\n".join(_NAME)
    if style == "colour":
        name = "\n".join(
            f"\x1b[38;5;{colour}m{row}\x1b[0m"
            for colour, row in zip(_YELLOW_TO_AMBER, _NAME, strict=True)
        )
    return f"{name}\n{__version__} · {_PURPOSE}"


def render_guide(command: str, usage: str, style: GuideStyle) -> str:
    groups = "\n".join(
        fill(
            names,
            initial_indent=f"  {title:<9}",
            subsequent_indent=" " * 11,
            width=39 if style == "compact" else 80,
            break_on_hyphens=False,
        )
        for title, names in _GROUPS
    )
    seed = "example.com" if style == "compact" else "https://example.com/"
    header = _header(style)
    start = f"{command} crawl {seed} --max-urls 10"
    summary = f"{command} summary --format table"
    issues = f"{command} issues --format table"
    if style == "compact":
        # A Windows console may advance as soon as the last cell is filled.
        indent = "  " if len(start) + 2 < 40 else ""
        usage = fill(usage, width=40, subsequent_indent="  ")
        gap = "" if "\n" in usage else "\n"
        return f"""{header}

First Crawl
  Run a small Crawl
{indent}{start}
  Review the summary
{indent}{summary}
  See Issues by Rule
{indent}{issues}
{gap}{usage}
  --version  Print version
  --help     Show help
Commands
{groups}
Add --help to a command for details."""

    return f"""{header}

First Crawl
  Start       {start}
  Summary     {summary}
  Issues      {issues}

{usage}
  --version  Print version   --help  Show help

Commands
{groups}
  More help  {command} <command> --help"""
