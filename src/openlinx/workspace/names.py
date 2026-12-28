"""Derive portable Workspace and Crawl labels from the first Seed."""

import re
from hashlib import sha256
from ipaddress import IPv6Address
from urllib.parse import urlsplit

from openlinx.crawl.urls import InvalidUrl, parse_seed
from openlinx.output.codes import INVALID_VALUE
from openlinx.output.diagnostics import OpenLinxError

_NAME = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?")
_GENERATED = re.compile(r"ipv6~[a-f0-9.-]{2,39}|host~[a-z0-9._-]{0,40}-[a-f0-9]{16}")
_DEVICE = re.compile(r"con|prn|aux|nul|(?:com|lpt)[1-9]")


def _portable_name(name: str) -> bool:
    return (
        _NAME.fullmatch(name) is not None
        and ".." not in name
        and _DEVICE.fullmatch(name.partition(".")[0]) is None
    )


def supplied_name(name: str, flag: str) -> str:
    if not _portable_name(name):
        raise OpenLinxError(
            INVALID_VALUE,
            f"{flag} needs a portable name, not a path or a reserved device name.",
            hint="Use 1 to 64 lowercase ASCII letters or digits. Single dots, hyphens and "
            "underscores are allowed between them.",
        )
    return name


def _ipv6_text(address: IPv6Address) -> str:
    # Some Python 3.12 releases render a mapped IPv4 address as two hex groups.
    # Use one spelling when creating and reopening the same Workspace.
    mapped = address.ipv4_mapped
    return f"::ffff:{mapped}" if mapped is not None else address.compressed


def storage_label(name: str) -> bool:
    if _GENERATED.fullmatch(name) is None:
        return _portable_name(name)
    if not name.startswith("ipv6~"):
        return True
    address = name.removeprefix("ipv6~").replace("-", ":")
    try:
        parsed = IPv6Address(address)
    except ValueError:
        return False
    if _ipv6_text(parsed) == address:
        return True
    # Keep Crawls written with the older two-group spelling visible by id and latest.
    mapped = parsed.ipv4_mapped
    if mapped is None:
        return False
    value = int(mapped)
    return address == f"::ffff:{value >> 16:x}:{value & 0xFFFF:x}"


def seed_label(seed: str) -> str:
    parsed = parse_seed(seed)
    if isinstance(parsed, InvalidUrl):
        raise TypeError("Naming a Crawl requires a valid first Seed.")
    host = urlsplit(parsed).hostname
    if not host:
        raise TypeError("A normalised Seed has no hostname.")
    host = host.removesuffix(".")
    if _portable_name(host):
        return host
    # Reserve ~ for generated labels so a literal hostname can never alias one.
    if ":" in host and "%" not in host:
        return "ipv6~" + _ipv6_text(IPv6Address(host)).replace(":", "-")
    readable = re.sub(r"[^a-z0-9._-]", "-", host[:40])
    digest = sha256(host.encode()).hexdigest()[:16]
    return f"host~{readable}-{digest}"
