"""Resolve reference URLs independently of Link policy."""

import re
from urllib.parse import urlsplit

from openlinx.crawl.urls import NormalizedUrl, normalize_url

# The URL Standard strips these around a reference and removes tabs and newlines inside it;
# urlsplit strips only the leading ones.
C0_OR_SPACE = "".join(map(chr, range(0x21)))
_TAB_OR_NEWLINE = str.maketrans("", "", "\t\n\r")
_SCHEME = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*):")
_HTTP_SCHEMES = frozenset({"http", "https"})
# In http and https URLs browsers read a backslash as a slash, before the query.
_SLASHES = "/\\"
_QUERY_OR_FRAGMENT = re.compile(r"[?#]")


def resolve_reference(
    base: str, raw: str, codec: str | None, strip_params: re.Pattern[str] | None
) -> NormalizedUrl | None:
    """The normalised URL a browser makes of a reference against `base`, or None."""
    joined = _joined(base, _cleaned(raw), codec)
    if joined is None:
        return None
    target = normalize_url(joined, strip_params)
    return target if isinstance(target, str) else None


def resolve_base(url: NormalizedUrl, href: str, codec: str | None) -> str:
    href = _cleaned(href)
    scheme = _SCHEME.match(href)
    # Keep a non-HTTP base so it cannot resolve a relative reference.
    if scheme is not None and scheme[1].lower() not in _HTTP_SCHEMES:
        return href
    joined = _joined(url, href, codec)
    if joined is None:
        return url
    # A final dot segment in a base names a directory for subsequent references.
    normalized = normalize_url(joined)
    return normalized if isinstance(normalized, str) else joined


def _cleaned(raw: str) -> str:
    return raw.strip(C0_OR_SPACE).translate(_TAB_OR_NEWLINE)


def _joined(base: str, reference: str, codec: str | None) -> str | None:
    """The http or https URL a browser makes of the reference, or None (URL Standard)."""
    base_scheme = base.partition(":")[0]
    match = _SCHEME.match(reference)
    if match is not None:
        scheme = match[1].lower()
        if scheme not in _HTTP_SCHEMES:
            return None
        # The base's own scheme makes a relative reference; the other one names a host.
        if scheme != base_scheme:
            return _with_host(scheme, reference[match.end() :], codec)
        reference = reference[match.end() :]
    if base_scheme not in _HTTP_SCHEMES:
        return None
    if reference[0:1] in ("/", "\\") and reference[1:2] in ("/", "\\"):
        return _with_host(base_scheme, reference, codec)
    joined = _join_path_reference(base, _forward_slashes(reference))
    return _query_encoded(joined, codec) if joined is not None else None


def _join_path_reference(base: str, reference: str) -> str | None:
    try:
        parts = urlsplit(base)
    except ValueError:
        return None
    if not parts.netloc:
        return None
    delimiter = _QUERY_OR_FRAGMENT.search(reference)
    end = delimiter.start() if delimiter is not None else len(reference)
    path, suffix = reference[:end], reference[end:]
    if not path:
        path = parts.path
        # An explicit question mark clears the inherited query even when it is empty.
        if not suffix.startswith("?") and parts.query:
            suffix = f"?{parts.query}{suffix}"
    elif not path.startswith("/"):
        directory, _, _ = parts.path.rpartition("/")
        path = f"{directory}/{path}"
    # Keep every segment so normalization can resolve literal and encoded dots in order.
    return f"{parts.scheme}://{parts.netloc}{path}{suffix}"


def _with_host(scheme: str, rest: str, codec: str | None) -> str | None:
    rest = _forward_slashes(rest.lstrip(_SLASHES))
    if rest[:1] in ("", "/", "?", "#"):
        return None
    return _query_encoded(f"{scheme}://{rest}", codec)


def _forward_slashes(reference: str) -> str:
    if "\\" not in reference:
        return reference
    end = _QUERY_OR_FRAGMENT.search(reference)
    split = end.start() if end is not None else len(reference)
    return reference[:split].replace("\\", "/") + reference[split:]


def _query_encoded(url: str, codec: str | None) -> str:
    if codec is None or url.isascii():
        return url
    url, hash_mark, fragment = url.partition("#")
    head, question_mark, query = url.partition("?")
    if query.isascii():
        return f"{url}{hash_mark}{fragment}"
    data = query.encode(codec, "xmlcharrefreplace")
    # The "#" of a character reference would otherwise end the query.
    encoded = "".join(chr(b) if b < 0x80 else f"%{b:02X}" for b in data).replace("#", "%23")
    return f"{head}{question_mark}{encoded}{hash_mark}{fragment}"
