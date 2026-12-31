"""Define store records and enumerations without loading SQLAlchemy."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, TypedDict

from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.diagnostics import Diagnostic
from openlinx.store.ids import crawl_log_path
from openlinx.store.rows import HandlerRows
from openlinx.workspace.discovery import Workspace
from openlinx.workspace.names import seed_label, supplied_name
from openlinx.workspace.tables import SecretPolicy, SecretSettings

type CrawlMode = Literal["links", "list", "sitemap"]

# A plain alias, not a type statement: Typer reads it as the choices of --scope.
ScopeKind = Literal["host", "subdomains", "subfolder"]


class RecordedScope(TypedDict):
    """crawl.scope."""

    mode: ScopeKind
    hosts: list[str]
    folder: str | None
    include: list[str]
    exclude: list[str]


type JournalMode = Literal["wal", "delete"]
type JournalSetting = Literal["auto", "wal", "delete"]
type CrawlState = Literal["running", "stopped", "completed", "failed", "interrupted"]
type RunEndState = Literal["completed", "stopped", "failed", "interrupted"]
# Why a Crawl or one of its runs ended early; the one value set of every such column.
type StopReason = Literal[
    "max_urls", "interrupt", "requested", "seed_unreachable", "site_unreachable", "write_failed"
]
# Rules applied, everything allowed, or everything disallowed or unanswered.
type RobotsState = Literal["ok", "missing", "unreachable"]
type HttpVersion = Literal["http_2", "http_1_1"]
type SkipReason = Literal[
    "excluded",
    "blocked_by_robots_txt",
    "robots_unreachable",
    "nofollow",
    "link_type_not_followed",
    "external_not_checked",
    "max_depth",
    "max_redirects",
    "url_too_long",
]
# The reasons a URL is recorded as skipped when it is discovered, never dispatched; a later
# followed Link re-queues a URL skipped for one of them.
type DiscoverySkipReason = Literal["nofollow", "link_type_not_followed", "max_redirects"]
type RedirectFailure = Literal["redirect_loop", "max_redirects"]
type LinkType = Literal[
    "hyperlink",
    "canonical",
    "pagination",
    "hreflang",
    "iframe",
    "meta_refresh",
    "http_refresh",
    "image",
    "css",
    "javascript",
    "video",
    "audio",
    "media",
    "amphtml",
    "mobile_alternate",
    "misc",
    "xml_sitemap",
    "sitemap_hreflang",
    "javascript_redirect",
]
# The elements and attributes that Link discovery reads.
type LinkElement = Literal[
    "a",
    "area",
    "link",
    "iframe",
    "frame",
    "meta",
    "img",
    "source",
    "video",
    "audio",
    "track",
    "embed",
    "object",
    "script",
]
type LinkAttribute = Literal["href", "src", "srcset", "poster", "data", "content"]
type RuleCategory = Literal[
    "response_codes",
    "security",
    "titles",
    "meta_descriptions",
    "headings",
    "canonicals",
    "directives",
    "content",
    "urls",
    "images",
]
type IssueType = Literal["issue", "warning", "opportunity"]
type Priority = Literal["high", "medium", "low"]
type AppliesTo = Literal["internal_urls", "internal_pages", "resources"]


@dataclass(frozen=True, slots=True, kw_only=True)
class LinkTypeInfo:
    requested: Literal["followed", "resource"] | None
    sources: tuple[tuple[LinkElement, LinkAttribute], ...]
    header: bool


# Discovery keeps the rel and parent conditions; the store also needs the request policy
# without importing discovery (023-fix-code-audit D12).
LINK_TYPES: Mapping[LinkType, LinkTypeInfo] = MappingProxyType(
    {
        "hyperlink": LinkTypeInfo(
            requested="followed", sources=(("a", "href"), ("area", "href")), header=False
        ),
        "canonical": LinkTypeInfo(requested="followed", sources=(("link", "href"),), header=True),
        "pagination": LinkTypeInfo(requested="followed", sources=(("link", "href"),), header=True),
        "hreflang": LinkTypeInfo(requested="followed", sources=(("link", "href"),), header=True),
        "iframe": LinkTypeInfo(
            requested="followed", sources=(("iframe", "src"), ("frame", "src")), header=False
        ),
        "meta_refresh": LinkTypeInfo(
            requested="followed", sources=(("meta", "content"),), header=False
        ),
        "http_refresh": LinkTypeInfo(requested="followed", sources=(), header=True),
        "image": LinkTypeInfo(
            requested="resource",
            sources=(("img", "src"), ("img", "srcset"), ("source", "srcset"), ("video", "poster")),
            header=False,
        ),
        "css": LinkTypeInfo(requested="resource", sources=(("link", "href"),), header=False),
        "javascript": LinkTypeInfo(
            requested="resource", sources=(("script", "src"),), header=False
        ),
        "video": LinkTypeInfo(
            requested="resource",
            sources=(("video", "src"), ("source", "src"), ("track", "src")),
            header=False,
        ),
        "audio": LinkTypeInfo(
            requested="resource",
            sources=(("audio", "src"), ("source", "src"), ("track", "src")),
            header=False,
        ),
        "media": LinkTypeInfo(
            requested="resource", sources=(("embed", "src"), ("object", "data")), header=False
        ),
        "amphtml": LinkTypeInfo(requested=None, sources=(("link", "href"),), header=False),
        "mobile_alternate": LinkTypeInfo(requested=None, sources=(("link", "href"),), header=False),
        "misc": LinkTypeInfo(requested=None, sources=(("link", "href"),), header=False),
        "xml_sitemap": LinkTypeInfo(requested=None, sources=(), header=False),
        "sitemap_hreflang": LinkTypeInfo(requested=None, sources=(), header=False),
        "javascript_redirect": LinkTypeInfo(requested=None, sources=(), header=False),
    }
)
RESOURCE_LINK_TYPES: frozenset[LinkType] = frozenset(
    link_type for link_type, info in LINK_TYPES.items() if info.requested == "resource"
)
type DeclaredIn = Literal["head", "body", "http_header"]
type DiscoveredVia = (
    Literal["seed"] | LinkType | Literal["redirect", "list", "sitemap_input", "sitemap_index"]
)
type FetchState = Literal["queued", "fetched", "error", "skipped"]
type FetchError = Literal[
    "dns_error",
    "connection_refused",
    "connection_error",
    "invalid_response",
    "watchdog",
    "record_failed",
    "timeout",
    "tls_error",
]
# extractor_error keeps parsed = 1; the others mean nothing came out of page preparation.
type ParseError = Literal[
    "extractor_error", "body_too_large", "unsupported_encoding", "worker_crashed", "parse_timeout"
]

# The --crawl value that selects the Crawl that started last.
LATEST = "latest"
DEFAULT_STOP_WAIT_SECONDS = 60


@dataclass(frozen=True)
class SecretNames:
    """Policies by flag or settings path and argv arities from the Command adapter."""

    flags: Mapping[str, SecretPolicy] = field(default_factory=dict)
    settings: SecretSettings = field(default_factory=dict)
    option_arities: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RecordedQueries:
    """Comparison data from a Crawl. Never execute these strings."""

    queries: tuple[tuple[str, str], ...]
    preview: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RuleRow:
    """The catalogue metadata and effective settings recorded when a Crawl starts."""

    id: str
    category: RuleCategory
    issue_type: IssueType
    priority: Priority
    applies_to: AppliesTo
    enabled: bool
    thresholds: dict[str, int]
    description: str
    why_it_matters: str
    how_to_fix: str
    reproduce_sql: str


@dataclass(frozen=True, slots=True)
class AffectedUrl:
    """A URL matched by a Rule, with its measured values when the Rule reports them."""

    url_id: int
    detail: dict[str, Any] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class UrlIssue:
    """One Rule's result for a URL, as stored in affected_urls."""

    rule_id: str
    url_id: int
    detail: dict[str, Any] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Issue:
    rule_id: str
    category: RuleCategory
    issue_type: IssueType
    priority: Priority
    affected_count: int


@dataclass(frozen=True, kw_only=True)
class NewCrawl:
    workspace: Workspace
    crawl_mode: CrawlMode
    seeds: Sequence[str]
    command_argv: Sequence[str]
    cwd: Path
    config: Mapping[str, Any]
    scope: RecordedScope
    # No defaults: a creator that forgot its secrets would record them, and one that forgot the
    # store.journal_mode setting would silently ignore it.
    secret_names: SecretNames
    journal_setting: JournalSetting
    rules: Sequence[RuleRow]
    section_crawl: bool
    settings_file: Path | None = None
    crawl_name: str | None = None
    sitemap_inputs: tuple[NormalizedUrl, ...] = ()

    @property
    def first_input(self) -> str:
        return self.sitemap_inputs[0] if self.sitemap_inputs else self.seeds[0]

    @property
    def file_label(self) -> str:
        if self.crawl_name is not None:
            return supplied_name(self.crawl_name, "--crawl-name")
        return seed_label(self.first_input)


@dataclass(frozen=True)
class CrawlFileIdentity:
    """A resolved filename and the filesystem identity observed there."""

    path: Path
    device: int
    inode: int


@dataclass(frozen=True, kw_only=True)
class CrawlFile:
    id: str
    path: Path
    identity: CrawlFileIdentity | None = field(default=None, compare=False)
    # A copy shares its id with the original. Follow-up Commands need the user's selection.
    by_path: bool = field(default=False, compare=False)
    workspace_root: Path | None = field(default=None, compare=False)

    @property
    def log_path(self) -> Path:
        """Locate the log next to the file verified at selection."""
        file = self.identity.path if self.identity is not None else self.path
        return crawl_log_path(file, self.id)


@dataclass(frozen=True, slots=True, kw_only=True)
class QueuedUrl:
    """A URL the frontier hands to the engine, with the row values its handlers get."""

    id: int
    url: NormalizedUrl
    crawl_depth: int
    discovered_via: DiscoveredVia
    found_on_url_id: int | None
    # The way the URL's Redirect Chain was first found: its own discovered_via, or for a
    # redirect target the first that is no redirect, so a redirected image is still a Resource.
    chain_via: DiscoveredVia
    # Monotonic time within this run. The crawl file carries no timer across Resume.
    redirect_at: float | None = None

    @property
    def sitemap_file(self) -> bool:
        """A redirect inherits the input's role, just as it does for a Resource."""
        return self.chain_via in ("sitemap_input", "sitemap_index")


@dataclass(frozen=True, slots=True, kw_only=True)
class NewUrl:
    """A Seed or a URL discovered from a response, with its initial Scope decision."""

    url: NormalizedUrl
    discovered_via: DiscoveredVia
    is_internal: bool
    in_scope: bool
    # Why none of the Page's Links to it is followed; None queues it.
    skip_reason: DiscoverySkipReason | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResponseHeaders:
    """A row of response_headers: the headers of a URL's last attempt."""

    url_id: int
    # As received, in order and letter case, with cookie values redacted.
    headers: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class UrlTally:
    """URL counts accumulated from a run's admission and the deltas of committed units."""

    discovered: int = 0
    fetched: int = 0
    errors: int = 0
    skipped: int = 0
    queued: int = 0
    processed: int = 0
    status_2xx: int = 0
    status_3xx: int = 0
    status_4xx: int = 0
    status_5xx: int = 0
    status_other: int = 0

    @classmethod
    def from_counts(cls, counts: "UrlCounts") -> "UrlTally":
        return cls(
            discovered=counts.discovered,
            fetched=counts.fetched,
            errors=counts.errors,
            skipped=counts.skipped,
            queued=counts.queued,
            processed=counts.processed or 0,
            status_2xx=counts.status_2xx,
            status_3xx=counts.status_3xx,
            status_4xx=counts.status_4xx,
            status_5xx=counts.status_5xx,
            status_other=counts.status_other,
        )

    def __add__(self, other: "UrlTally") -> "UrlTally":
        return UrlTally(
            discovered=self.discovered + other.discovered,
            fetched=self.fetched + other.fetched,
            errors=self.errors + other.errors,
            skipped=self.skipped + other.skipped,
            queued=self.queued + other.queued,
            processed=self.processed + other.processed,
            status_2xx=self.status_2xx + other.status_2xx,
            status_3xx=self.status_3xx + other.status_3xx,
            status_4xx=self.status_4xx + other.status_4xx,
            status_5xx=self.status_5xx + other.status_5xx,
            status_other=self.status_other + other.status_other,
        )

    def __sub__(self, other: "UrlTally") -> "UrlTally":
        return UrlTally(
            discovered=self.discovered - other.discovered,
            fetched=self.fetched - other.fetched,
            errors=self.errors - other.errors,
            skipped=self.skipped - other.skipped,
            queued=self.queued - other.queued,
            processed=self.processed - other.processed,
            status_2xx=self.status_2xx - other.status_2xx,
            status_3xx=self.status_3xx - other.status_3xx,
            status_4xx=self.status_4xx - other.status_4xx,
            status_5xx=self.status_5xx - other.status_5xx,
            status_other=self.status_other - other.status_other,
        )


@dataclass(frozen=True, slots=True)
class Recording:
    """What a URL's unit recorded, including the redirect outcome known only at write time."""

    recorded: bool
    tally: UrlTally
    redirect_failure: RedirectFailure | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class UrlCounts:
    """The urls counts of a Crawl's result, by fetch_state, by parsed and by status class."""

    discovered: int
    fetched: int
    errors: int
    skipped: int
    queued: int
    pages: int
    status_2xx: int
    status_3xx: int
    status_4xx: int
    status_5xx: int
    status_other: int
    processed: int | None = None


@dataclass(frozen=True, slots=True)
class RunLaunch:
    """Metadata the admitting process publishes for the run it owns."""

    command_argv: tuple[str, ...] = ()
    detached: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedCrawl:
    """What a continue builds its run from: the file alone."""

    state: CrawlState
    command_argv: tuple[str, ...]
    crawl_mode: CrawlMode
    config: dict[str, Any]
    rule_queries: RecordedQueries | None
    scope: RecordedScope
    seeds: tuple[str, ...]
    warnings: tuple[Diagnostic, ...]
    first_sitemap: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CrawlSummary:
    """What a Crawl's result reports from its crawl and seeds rows."""

    state: CrawlState
    stop_reason: StopReason | None
    crawl_mode: CrawlMode
    section_crawl: bool
    started_at: str
    seed: str | None
    seed_count: int


@dataclass(frozen=True, kw_only=True)
class RunTiming:
    """The times needed to account for one run of a Crawl."""

    started_at: datetime
    ended_at: datetime | None
    heartbeat_at: datetime | None
    end_state: RunEndState | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Redirect:
    """A 3xx response's redirect: its raw Location header, the URL it leads to at the URL's
    depth, None without a usable Location, and the hop limit the unit holds that URL to,
    counting back over the file (022-add-fetch-policy D2)."""

    location: str | None
    target: NewUrl | None
    max_redirects: int
    redirect_at: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SitemapInput:
    """A listed Seed or sitemap file with its provisional Scope flags."""

    url_id: int
    url: NormalizedUrl
    listed: bool
    is_internal: bool
    in_scope: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Reclassified:
    """A URL's flags decided again against the settled Scope."""

    url_id: int
    is_internal: bool
    in_scope: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Provenance:
    """How a URL was found, as its dispatch read it from the URL's queued row."""

    crawl_depth: int
    discovered_via: DiscoveredVia
    found_on_url_id: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FetchedUrl:
    """A URL whose response arrived, with the URLs discovered from it."""

    url_id: int
    provenance: Provenance
    status_code: int
    # The Content-Type header as received; NULL without one.
    content_type: str | None
    fetched_at: datetime
    response_time_ms: int
    parsed: bool
    attempt_count: int
    # A 3xx response's redirect; None for any other status.
    redirect: Redirect | None
    parse_error: ParseError | None = None
    parse_error_message: str | None = None
    body_truncated: bool = False
    content_encoding: str | None = None
    size_bytes: int | None = None
    transferred_bytes: int | None = None
    # NULL when robots.txt was not checked.
    blocked_by_robots_txt: bool | None = None
    discovered: tuple[NewUrl, ...] = ()
    # What the handlers returned, written in the same unit.
    rows: tuple[HandlerRows[Any], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class SkippedUrl:
    """A URL recorded without a request, with what the handlers returned for it."""

    url_id: int
    skip_reason: SkipReason
    # The skip was decided on it: a URL lowered or raised since then is decided again.
    provenance: Provenance
    blocked_by_robots_txt: bool | None = None
    rows: tuple[HandlerRows[Any], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ErroredUrl:
    """A URL whose request got no HTTP response, with what the handlers returned for it."""

    url_id: int
    provenance: Provenance
    fetch_error: FetchError
    fetch_error_message: str
    # None without a request of its own: its origin's robots.txt got no response.
    fetched_at: datetime | None
    # 0 without a request of its own.
    attempt_count: int
    blocked_by_robots_txt: bool | None = None
    rows: tuple[HandlerRows[Any], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class RobotsTxtRecord:
    """What an origin's robots.txt request gave, for the origin's row."""

    origin: str
    state: RobotsState
    status_code: int | None
    fetch_error: FetchError | None = None
    fetch_error_message: str | None = None
    fetched_at: datetime
    text: str | None
    crawl_delay_ms: int | None
    sitemaps: tuple[str, ...]
