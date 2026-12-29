"""Unpack an RC1 Crawl into a separate file for each test."""

import gzip
from pathlib import Path
from typing import Literal


def copy_rc1(file: Path, sample: Literal["four", "pending"]) -> None:
    archive = Path(__file__).with_name("fixtures") / f"rc1-{sample}.sqlite.gz"
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("xb") as destination:
        destination.write(gzip.decompress(archive.read_bytes()))
