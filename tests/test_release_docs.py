"""Check the public pre-release install examples and crawler identity link."""

import re
import shlex
import tomllib
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from openlinx.crawl.fetch.fetcher import DEFAULT_USER_AGENT
from tests.support.cli import REPO_ROOT


def test_the_documented_install_selects_the_pre_release() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    install = re.search(r"^## Install\n(.*?)(?=^## )", readme, re.M | re.S)
    assert install is not None, "README needs an Install section"
    commands = [
        shlex.split(line)
        for line in install[1].splitlines()
        if line.startswith(("uv tool install ", "pipx install "))
    ]
    assert [command[:-3] for command in commands] == [
        ["uv", "tool", "install"],
        ["pipx", "install"],
    ]

    metadata = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    for command in commands:
        python_flag, interpreter, package = command[-3:]
        assert python_flag == "--python"
        assert interpreter == "3.14"
        assert interpreter in SpecifierSet(metadata["requires-python"])
        requirement = Requirement(package)
        assert requirement.name == "openlinx"
        assert str(requirement.specifier) == "==0.1.0rc1"

    assert "CLI" in install[1]
    assert re.search(r"\b(CLI|command.line)\b", metadata["description"], re.I)
    assert "MCP" not in metadata["description"].upper()


def test_the_default_user_agent_points_to_a_release_document() -> None:
    link = re.search(r"\(\+(https://[^)]+)\)$", DEFAULT_USER_AGENT)
    assert link is not None
    target = urlsplit(link[1])
    assert (target.netloc, target.path) == (
        "github.com",
        "/openlinx/openlinx/blob/main/docs/crawler.md",
    )
    document = REPO_ROOT / target.path.removeprefix("/openlinx/openlinx/blob/main/")
    assert document.is_file(), document
    assert document.read_text(encoding="utf-8"), document
