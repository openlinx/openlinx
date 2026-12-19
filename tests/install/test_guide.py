"""Check installer commands as readers see them in the guide."""

from pathlib import Path

GUIDE = Path(__file__).resolve().parents[2] / "docs/installation.md"


def test_posix_install_examples_use_the_candidate_and_document_the_options() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    url = "https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh"
    assert f'(s=$(curl -fsSL {url}) && [ -n "$s" ] || exit 1; sh -c "$s" sh)' in guide.splitlines()
    assert f"curl -fsSL {url} -o install.sh" in guide.splitlines()
    assert "sh -s -- <options>" in guide
    for option in (
        "--yes",
        "-y",
        "--no-skill",
        "--package",
        "--no-modify-path",
        "--dry-run",
        "--help",
    ):
        assert f"`{option}`" in guide
