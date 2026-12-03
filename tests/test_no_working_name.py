"""Guard the product and Crawl Mode names in tracked files."""

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
# Archived plans retain historical names. Elsewhere only specific historical
# references and the old SQLite value are allowed.
ARCHIVE = "openspec/changes/archive/"
THIS_GUARD = "tests/test_no_working_name.py"
KEPT_LINES = {
    "docs/adr/0006-functional-core-frozen-records-protocols.md": {
        "The code already follows it. Measured on `main` at f5abc9e (2026-10-11), "
        "`src/spider` has:",
    },
    "docs/schema.md": {
        "contain `spider` in `crawl_mode`. A SQL query returns the value recorded in the file.",
    },
    "src/openlinx/store/reading.py": {
        'def decode_crawl_mode(value: CrawlMode | Literal["spider"]) -> CrawlMode:',
        'return "links" if value == "spider" else value',
    },
    "tests/rules/test_preview_continue.py": {
        'assert crawl_row(file)["crawl_mode"] == "spider"',
        ') == ("links", "links", "links", [["spider"]])',
        'assert crawl_row(selected.path)["crawl_mode"] == "spider"',
    },
}
STORE_COMPATIBILITY_LINES = {
    "For a supported crawl file with the earlier value `spider`, the Store SHALL read",
    "`spider`, and the crawl file has the same SHA-256 after each read",
    "and SQLite still stores `spider`",
}
KEPT_LINES["openspec/specs/crawl-store/spec.md"] = STORE_COMPATIBILITY_LINES
KEPT_LINES["openspec/changes/rename-crawl-mode-links/specs/crawl-store/spec.md"] = (
    STORE_COMPATIBILITY_LINES
)
WORKING_NAME = re.compile("spider", re.IGNORECASE)


def tracked_text_files(root: Path) -> list[str]:
    listing = subprocess.run(
        # The fake home hides the global .gitconfig, and with it any safe.directory entry.
        ["git", "-c", f"safe.directory={root.as_posix()}", "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [
        path
        for path in listing.split("\0")
        if path and path != THIS_GUARD and not path.startswith(ARCHIVE)
    ]


def working_names(root: Path) -> list[str]:
    hits = []
    for path in tracked_text_files(root):
        file = root / path
        if not file.is_file():
            continue
        if WORKING_NAME.search(path):
            hits.append(path)
        data = file.read_bytes()
        if b"\0" in data:
            continue
        # Fixture pages hold bytes in legacy encodings on purpose.
        kept = KEPT_LINES.get(path, set())
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), start=1):
            if line.strip() not in kept and WORKING_NAME.search(line):
                hits.append(f"{path}:{number}: {line.strip()}")
    return hits


def test_no_file_uses_the_working_name() -> None:
    assert working_names(REPO_ROOT) == [], (
        "the working name is used: name the tool through openlinx.naming, call the Crawl "
        "Mode Follow links, and preserve the old spelling only where KEPT_LINES allows it"
    )
