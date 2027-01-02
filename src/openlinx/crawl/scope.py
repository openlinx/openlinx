"""Decide URL membership from ScopeRules built from the Seeds."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from ipaddress import IPv4Address
from typing import TYPE_CHECKING

from openlinx.crawl.urls import NormalizedUrl, host_key, url_path, without_www
from openlinx.store.records import Reclassified, RecordedScope, ScopeKind, SkipReason

if TYPE_CHECKING:
    from publicsuffixlist import PublicSuffixList

    from openlinx.crawl.references import DiscoveredLink


MAX_URL_LENGTH = 2000


@dataclass(frozen=True, slots=True)
class ScopeDecision:
    is_internal: bool
    in_scope: bool
    skip_reason: SkipReason | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopeRules:
    # Keep encounter order for recording and the first host for Follow links redirects.
    seed_hosts: tuple[str, ...]
    _hosts: frozenset[str] = field(init=False, repr=False, compare=False)
    mode: ScopeKind = "host"
    # Filled with --scope subdomains only: a host is internal when its registrable domain is one.
    registrable_domains: frozenset[str] = frozenset()
    folder: str | None = None
    include: tuple[re.Pattern[str], ...] = ()
    exclude: tuple[re.Pattern[str], ...] = ()

    def __post_init__(self) -> None:
        # A large input can have a different host per Seed. Test membership once per Link.
        object.__setattr__(self, "_hosts", frozenset(self.seed_hosts))

    @property
    def section_crawl(self) -> bool:
        # --exclude alone narrows a whole-site Crawl; it makes no Section Crawl.
        return self.folder is not None or bool(self.include)

    @classmethod
    def from_json(cls, recorded: RecordedScope) -> "ScopeRules":
        """Rebuild Scope rules from crawl.scope when continuing a Crawl."""
        hosts = recorded["hosts"]
        return cls(
            seed_hosts=tuple(hosts),
            mode=recorded["mode"],
            # The subdomains record lists registrable domains, or the Seed host when it has none.
            registrable_domains=frozenset(
                host for host in hosts if _registrable_domain(host) == host
            )
            if recorded["mode"] == "subdomains"
            else frozenset(),
            folder=recorded["folder"],
            include=tuple(re.compile(pattern) for pattern in recorded["include"]),
            exclude=tuple(re.compile(pattern) for pattern in recorded["exclude"]),
        )

    def to_json(self) -> RecordedScope:
        """Serialize the Scope rules in the form stored in crawl.scope."""
        hosts = self.seed_hosts
        if self.mode == "subdomains":
            # IP addresses and single labels stay exact, even alongside registrable domains.
            hosts = tuple(dict.fromkeys(_registrable_domain(host) or host for host in hosts))
        return {
            "mode": self.mode,
            "hosts": list(hosts),
            "folder": self.folder,
            "include": [pattern.pattern for pattern in self.include],
            "exclude": [pattern.pattern for pattern in self.exclude],
        }

    def admitting_the_domain_of(self, url: NormalizedUrl) -> "ScopeRules":
        """These rules, with every host of the registrable domain of `url` internal too: the
        provisional Scope of a Seed's Redirect Chain (022-add-fetch-policy D3)."""
        domain = _registrable_domain(host_key(url))
        if domain is None:
            return self
        return replace(self, registrable_domains=self.registrable_domains | {domain})

    def widened_to(self, url: NormalizedUrl) -> "ScopeRules | None":
        """These rules with the host of `url` as a Seed host, when it is outside them, of the
        registrable domain of the first Seed host and inside the Seed's folder; None otherwise."""
        host = host_key(url)
        if self.decide(url).is_internal or not self._in_folder(url):
            return None
        domain = _registrable_domain(host)
        if domain is None or domain != _registrable_domain(self.seed_hosts[0]):
            return None
        return replace(self, seed_hosts=(*self.seed_hosts, host))

    def is_out_of_scope(self, url: NormalizedUrl) -> bool:
        """Whether a Seed's chain that ends on `url` leaves the Crawl's Scope: `url` is on another
        registrable domain than the first Seed host's, or on another host when that has none,
        such as an IP address, or outside the Seed's folder (022-add-fetch-policy D3)."""
        host = host_key(url)
        seed_host = self.seed_hosts[0]
        domain, seed_domain = _registrable_domain(host), _registrable_domain(seed_host)
        off_site = host != seed_host if seed_domain is None else domain != seed_domain
        return off_site or not self._in_folder(url)

    def _in_folder(self, url: NormalizedUrl) -> bool:
        return self.folder is None or url_path(url).startswith(self.folder)

    def reclassify(self, url_id: int, url: NormalizedUrl) -> Reclassified:
        """Return the flags to record for a URL found before Scope settled."""
        decision = self.decide(url)
        return Reclassified(
            url_id=url_id, is_internal=decision.is_internal, in_scope=decision.in_scope
        )

    def decide(self, url: NormalizedUrl) -> ScopeDecision:
        host = host_key(url)
        is_internal = host in self._hosts or (
            bool(self.registrable_domains) and _registrable_domain(host) in self.registrable_domains
        )
        if len(url) > MAX_URL_LENGTH:
            # Reject long URLs before user regexes run over them (022-add-fetch-policy D12).
            return ScopeDecision(
                is_internal=is_internal, in_scope=False, skip_reason="url_too_long"
            )
        if any(pattern.search(url) for pattern in self.exclude):
            return ScopeDecision(is_internal=is_internal, in_scope=False, skip_reason="excluded")
        in_folder = self._in_folder(url)
        included = not self.include or any(pattern.search(url) for pattern in self.include)
        return ScopeDecision(
            is_internal=is_internal, in_scope=is_internal and in_folder and included
        )


def input_scope(
    seeds: Iterable[NormalizedUrl],
    *,
    scope: ScopeKind = "host",
    include: tuple[re.Pattern[str], ...] = (),
    exclude: tuple[re.Pattern[str], ...] = (),
) -> ScopeRules:
    """List and Sitemap modes name their own hosts before Page requests begin."""
    hosts = tuple(dict.fromkeys(host_key(url) for url in seeds))
    domains = (
        frozenset(domain for host in hosts if (domain := _registrable_domain(host)))
        if scope == "subdomains"
        else frozenset()
    )
    return ScopeRules(
        seed_hosts=hosts, mode=scope, registrable_domains=domains, include=include, exclude=exclude
    )


def scope_rules(
    seed: NormalizedUrl,
    *,
    scope: ScopeKind = "host",
    include: tuple[re.Pattern[str], ...] = (),
    exclude: tuple[re.Pattern[str], ...] = (),
) -> ScopeRules:
    host = host_key(seed)
    domain = _registrable_domain(host)
    # One way only: a www Seed never admits the apex, which the user did not name.
    www = (f"www.{host}",) if domain == host else ()
    path = url_path(seed)
    return ScopeRules(
        seed_hosts=(host, *www),
        mode=scope,
        registrable_domains=frozenset({domain})
        if scope == "subdomains" and domain
        else frozenset(),
        folder=path[: path.rfind("/") + 1] if scope == "subfolder" else None,
        include=include,
        exclude=exclude,
    )


# Hosts repeat across a Crawl, and the Public Suffix List lookup walks the host's labels.
@lru_cache(maxsize=1024)
def _registrable_domain(host: str) -> str | None:
    # The list would call "0.1" the registrable domain of 127.0.0.1, and a single label has none.
    bare = host.strip(".")
    if host.startswith("[") or "." not in bare or _is_ipv4(bare):
        return None
    return _public_suffixes().privatesuffix(host)


# The bundled list takes about 56 ms to parse; one copy serves the process.
@lru_cache(maxsize=1)
def _public_suffixes() -> "PublicSuffixList":
    from publicsuffixlist import PublicSuffixList  # off the startup path

    return PublicSuffixList()


def _is_ipv4(host: str) -> bool:
    try:
        IPv4Address(host)
    except ValueError:
        return False
    return True


def apex_seed_named_by_page(
    seed: NormalizedUrl, links: Iterable["DiscoveredLink"], rules: ScopeRules
) -> NormalizedUrl | None:
    """The Seed on its apex host, when the Seed is www. plus a registrable domain, its Page names
    the apex by its first canonical to either host or by more hyperlinks than to the Seed's
    host, and the Scope leaves that Seed out (020-add-crawl-core D4)."""
    host = host_key(seed)
    apex = host.removeprefix("www.")
    if apex == host or _registrable_domain(apex) != apex:
        return None
    apex_seed = without_www(seed)
    # The warning says the apex part of the site is outside the Crawl: not so when it is in.
    if not _names_apex(links, host, apex) or rules.decide(apex_seed).in_scope:
        return None
    return apex_seed


def _names_apex(links: Iterable["DiscoveredLink"], host: str, apex: str) -> bool:
    to_apex = to_seed_host = 0
    for link in links:
        target_host = host_key(link.target)
        # The first canonical to either host is the Page's own word on which one is the site.
        if link.type == "canonical" and target_host in (apex, host):
            return target_host == apex
        if link.type == "hyperlink":
            to_apex += target_host == apex
            to_seed_host += target_host == host
    return to_apex > to_seed_host
