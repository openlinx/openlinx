"""Read the ordered Seeds of a List Crawl without consulting the filesystem."""

import re
from codecs import BOM_UTF8, BOM_UTF16_BE, BOM_UTF16_LE
from collections.abc import Iterator
from dataclasses import dataclass

from openlinx.crawl.urls import InvalidUrl, NormalizedUrl, normalize_url
from openlinx.output.codes import LIST_INVALID_LINES
from openlinx.output.diagnostics import Diagnostic


@dataclass(frozen=True, slots=True)
class Seed:
    """The Store keeps the input spelling even when the frontier uses a different URL."""

    given: str
    url: NormalizedUrl


@dataclass(frozen=True)
class ListedSeeds:
    seeds: tuple[Seed, ...]
    warnings: tuple[Diagnostic, ...]

    def distinct(self, strip_params: re.Pattern[str] | None) -> tuple[Seed, ...]:
        """The first valid Seed selects the Workspace, which can supply strip_params."""
        if strip_params is None:
            return self.seeds
        distinct: dict[NormalizedUrl, Seed] = {}
        for seed in self.seeds:
            url = normalize_url(seed.given, strip_params) if "?" in seed.url else seed.url
            if isinstance(url, InvalidUrl):
                raise RuntimeError("Stripping parameters invalidated a valid Seed.")
            if url not in distinct:
                distinct[url] = Seed(seed.given, url)
        return tuple(distinct.values())


def read_list(data: bytes) -> ListedSeeds:
    seeds: dict[NormalizedUrl, Seed] = {}
    invalid = 0
    for text in _lines(data):
        if text is None:
            invalid += 1
            continue
        if not text or text.startswith("#"):
            continue
        url = normalize_url(text)
        if isinstance(url, InvalidUrl):
            invalid += 1
        elif url not in seeds:
            seeds[url] = Seed(text, url)
    warnings: tuple[Diagnostic, ...] = ()
    if invalid:
        warnings = (
            Diagnostic.of(
                LIST_INVALID_LINES,
                f"Skipped invalid lines in the URL list ({invalid}).",
                hint="Use one HTTP or HTTPS URL per line.",
                details={"count": invalid},
            ),
        )
    return ListedSeeds(tuple(seeds.values()), warnings)


def _lines(data: bytes) -> Iterator[str | None]:
    """Decode each line strictly, so bad bytes invalidate only that line."""
    if data.startswith(BOM_UTF16_LE):
        encoding, start = "utf-16-le", 2
    elif data.startswith(BOM_UTF16_BE):
        encoding, start = "utf-16-be", 2
    else:
        encoding, start = "utf-8", len(BOM_UTF8) if data.startswith(BOM_UTF8) else 0
    lf = "\n".encode(encoding)
    while start < len(data):
        end = data.find(lf, start)
        # A match between two UTF-16 code units is part of the text.
        while end != -1 and end % len(lf):
            end = data.find(lf, end + 1)
        if end == -1:
            end = len(data)
        try:
            yield data[start:end].decode(encoding).strip()
        except UnicodeDecodeError:
            yield None
        start = end + len(lf)
