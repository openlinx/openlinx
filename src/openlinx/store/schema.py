"""Declare the complete public crawl-file schema and its constraints."""

from collections.abc import Iterable
from typing import Any, Literal, get_args, get_origin

from sqlalchemy import (
    REAL,
    CheckConstraint,
    Column,
    ColumnElement,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Select,
    Table,
    Text,
    func,
    literal_column,
    or_,
    select,
)
from sqlalchemy.sql.ddl import CreateView

from openlinx.naming import COMMAND_NAME, SETTINGS_FILE_NAME
from openlinx.store.page_records import (
    HtmlSource,
    Indexability,
    IndexabilityStatus,
    LinkPosition,
    Readability,
    RedirectType,
    SameSite,
)
from openlinx.store.records import (
    AppliesTo,
    CrawlMode,
    CrawlState,
    DeclaredIn,
    DiscoveredVia,
    FetchError,
    FetchState,
    HttpVersion,
    IssueType,
    JournalMode,
    LinkAttribute,
    LinkElement,
    LinkType,
    ParseError,
    Priority,
    RobotsState,
    RuleCategory,
    RunEndState,
    SkipReason,
    StopReason,
)
from openlinx.store.types import Flag, Json, Timestamp


def literal_values(alias: Any) -> list[str]:
    """The values of a Literal alias in order, through unions of Literals and other aliases."""
    value = getattr(alias, "__value__", alias)
    if get_origin(value) is Literal:
        return list(get_args(value))
    return [item for member in get_args(value) for item in literal_values(member)]


# Version 1 lasts until post-v0.1 schema changes introduce migrations (015-add-crawl-store D5).
SCHEMA_VERSION = 1
CRAWL_MODES = literal_values(CrawlMode)
CRAWL_STATES = literal_values(CrawlState)
JOURNAL_MODES = literal_values(JournalMode)

metadata = MetaData()


def _checks(table_name: str, columns: tuple[Column[Any], ...]) -> list[CheckConstraint]:
    checks = []
    for column in columns:
        if "values" in column.info:
            checks.append(
                CheckConstraint(
                    one_of(column, column.info["values"]),
                    name=f"{table_name}_{column.name}_values",
                )
            )
        if isinstance(column.type, Flag):
            checks.append(
                CheckConstraint(column.in_([0, 1]), name=f"{table_name}_{column.name}_flag")
            )
    return checks


def one_of(column: ColumnElement[Any], values: Iterable[str]) -> ColumnElement[bool]:
    """An OR chain of statement literals, never IN: SQLite builds an ephemeral index for an IN
    list of more than two values again on every row of an executemany (ADR-0005)."""
    return or_(*(column == literal_column(f"'{value}'") for value in values))


def public_tables() -> list[Table]:
    """Public tables and views in declaration order."""
    return [table for table in metadata.tables.values() if not table.name.startswith("_")]


def public_table(
    name: str, *columns: Column[Any], comment: str, change: int, without_rowid: bool = False
) -> Table:
    """The one way to declare a public table: STRICT, with the CHECKs its columns' values call for.

    STRICT refuses the FLOAT and DOUBLE that `Float` and `Double` declare: a real number is `REAL`.
    """
    return Table(
        name,
        metadata,
        *columns,
        *_checks(name, columns),
        comment=comment,
        info={"change": change},
        sqlite_strict=True,
        sqlite_with_rowid=not without_rowid,
    )


def public_view(
    name: str, *columns: Column[Any], query: Select[Any], comment: str, change: int
) -> Table:
    """Declare a public view with the column metadata exposed by the schema Command.

    SQLite's view metadata loses nullability and declared types of computed columns.
    """
    # Checked before CreateView, which adds the view to the metadata.
    if [column.name for column in query.selected_columns] != [column.name for column in columns]:
        raise TypeError(f"The view {name} declares other columns than its query selects.")
    view = CreateView(query, name, metadata=metadata).table
    for declared in columns:
        column = view.c[declared.name]
        column.type = declared.type
        column.nullable = declared.nullable
        column.comment = declared.comment
        column.info.update(declared.info)
    view.comment = comment
    view.info["change"] = change
    return view


crawl = public_table(
    "crawl",
    Column("id", Text, primary_key=True, comment="The crawl id."),
    Column(
        "crawl_mode",
        Text,
        nullable=False,
        comment="How the Crawl finds URLs.",
        info={"values": CRAWL_MODES},
    ),
    Column(
        "section_crawl",
        Flag,
        nullable=False,
        comment="1 for a Section Crawl, whose Scope is one part of a site, otherwise 0.",
    ),
    Column(
        "scope",
        Json,
        nullable=False,
        comment="The resolved Scope, as an object of mode, hosts, folder, include and exclude.",
    ),
    Column(
        "state",
        Text,
        nullable=False,
        comment="The Crawl State.",
        info={"values": CRAWL_STATES},
    ),
    Column("started_at", Timestamp, nullable=False, comment="When the Crawl started."),
    Column(
        "completed_at",
        Timestamp,
        comment="When the state became completed; NULL in every other state.",
    ),
    Column(
        "health_score",
        Integer,
        comment="Derived: The Health Score from the last post-crawl pass. "
        "NULL for a Crawl without Internal Pages.",
    ),
    Column(
        "health_internal_page_count",
        Integer,
        comment="Derived: The number of Internal Pages in the last post-crawl pass.",
    ),
    Column(
        "health_affected_page_count",
        Integer,
        comment="Derived: The number of Internal Pages with an Issue-type Issue from an enabled "
        "Rule in the last post-crawl pass.",
    ),
    Column(
        "health_calculated_at",
        Timestamp,
        comment="Derived: When the last post-crawl pass calculated the Health Score.",
    ),
    Column(
        "stop_reason",
        Text,
        comment="Why the Crawl ended early: max_urls, interrupt or requested for a stopped Crawl, "
        "seed_unreachable, site_unreachable or write_failed for a failed one; NULL while it "
        "runs and when it is completed.",
        info={"values": literal_values(StopReason)},
    ),
    Column(
        "warnings",
        Json,
        nullable=False,
        comment="The Crawl's warnings, as an array of diagnostics of level, code, message, hint "
        "and details; [] when the Crawl is created.",
    ),
    Column(
        "command_argv",
        Json,
        nullable=False,
        comment="The command line as an array that starts with the command name, secrets redacted.",
    ),
    Column("cwd", Text, nullable=False, comment="The absolute folder the Command ran in."),
    Column(
        "settings_file",
        Text,
        comment="The absolute path of the settings file that was read, or NULL without one.",
    ),
    Column(
        "config",
        Json(wide_integers=True),
        nullable=False,
        comment="The resolved settings and service-owned request_policy metadata, "
        "secrets redacted.",
    ),
    Column(
        "tool_version",
        Text,
        nullable=False,
        comment="The version of the tool that created the Crawl.",
    ),
    Column(
        "schema_version",
        Integer,
        nullable=False,
        comment="The schema version of this file, also stored as SQLite's user_version.",
    ),
    Column(
        "journal_mode",
        Text,
        nullable=False,
        comment="The SQLite journal mode the file was created with.",
        info={"values": JOURNAL_MODES},
    ),
    Column(
        "python_version",
        Text,
        nullable=False,
        comment="The Python version that created the Crawl.",
    ),
    Column(
        "platform",
        Text,
        nullable=False,
        comment="The operating system that created the Crawl, as Python describes it.",
    ),
    comment="The Crawl's metadata, in exactly one row.",
    change=15,
)

crawl_runs = public_table(
    "crawl_runs",
    Column("id", Integer, primary_key=True, comment="The run number, starting at 1."),
    Column("started_at", Timestamp, nullable=False, comment="When the run started."),
    Column("ended_at", Timestamp, comment="When the run ended, if recorded."),
    Column(
        "command_argv",
        Json,
        nullable=False,
        comment="The run's command line as a JSON array, with secrets redacted; "
        "[] without a command line.",
    ),
    Column("detached", Flag, nullable=False, comment="1 for a detached run, otherwise 0."),
    Column("pid", Integer, nullable=False, comment="Process id of the run."),
    Column("heartbeat_at", Timestamp, comment="When the run last reported it was alive."),
    Column("discovered_count", Integer, nullable=False, comment="URLs discovered by the Crawl."),
    Column("fetched_count", Integer, nullable=False, comment="URLs with a recorded response."),
    Column("error_count", Integer, nullable=False, comment="URLs whose request ended in an error."),
    Column("skipped_count", Integer, nullable=False, comment="URLs skipped by the Crawl."),
    Column("queued_count", Integer, nullable=False, comment="URLs waiting to be requested."),
    Column(
        "processed_count",
        Integer,
        nullable=False,
        comment="Distinct URLs with a committed fetched or error outcome in any run.",
    ),
    Column("status_2xx_count", Integer, nullable=False, comment="Responses with a 2xx status."),
    Column("status_3xx_count", Integer, nullable=False, comment="Responses with a 3xx status."),
    Column("status_4xx_count", Integer, nullable=False, comment="Responses with a 4xx status."),
    Column("status_5xx_count", Integer, nullable=False, comment="Responses with a 5xx status."),
    Column(
        "status_other_count",
        Integer,
        nullable=False,
        comment="Responses outside the 2xx to 5xx status classes.",
    ),
    Column(
        "urls_per_second",
        REAL,
        comment="URL requests per second in the run's most recent 60 seconds.",
    ),
    Column(
        "requested_count",
        Integer,
        comment="URL requests charged to the Crawl's limit, including requests in flight.",
    ),
    Column("paused_since", Timestamp, comment="When the last heartbeat's network pause began."),
    Column("stop_after", Integer, comment="The last Stop request id before this run, or 0."),
    Column(
        "end_state",
        Text,
        comment="The Crawl State at the end of the run, or NULL while it runs.",
        info={"values": literal_values(RunEndState)},
    ),
    Column(
        "stop_reason",
        Text,
        comment="Why the run stopped or failed.",
        info={"values": literal_values(StopReason)},
    ),
    Column("error", Json, comment="The diagnostic of a failed run."),
    comment="One row per run of the Crawl.",
    change=60,
)

control_requests = public_table(
    "control_requests",
    Column("id", Integer, primary_key=True, comment="The request id."),
    Column(
        "kind",
        Text,
        nullable=False,
        info={"values": ["stop"]},
        comment="What is requested.",
    ),
    Column("requested_at", Timestamp, nullable=False, comment="When the request was written."),
    Column(
        "requested_by_pid",
        Integer,
        nullable=False,
        comment="Process id of the Command that wrote the request.",
    ),
    Column("handled_at", Timestamp, comment="When the crawl process acted on it; NULL until then."),
    Column(
        "handled_by_run_id",
        Integer,
        ForeignKey("crawl_runs.id"),
        comment="The run that acted on the request; NULL until then.",
    ),
    comment="Requests from a separate process to control the Crawl.",
    change=60,
)
control_requests.info["control"] = True

seeds = public_table(
    "seeds",
    Column(
        "position",
        Integer,
        primary_key=True,
        autoincrement=False,
        comment="The 1-based order in which the Seed was given.",
    ),
    Column("url", Text, nullable=False, comment="The Seed URL as given."),
    comment="Seeds in input order. Sitemap mode records the first spelling listed for each "
    "normalised URL, including URLs also read as sitemap files.",
    change=15,
)

urls = public_table(
    "urls",
    Column(
        "id",
        Integer,
        primary_key=True,
        comment="Row id, stable for the life of the crawl file; it grows in the order URLs are "
        "first recorded, and is the dispatch order within a Crawl Depth.",
    ),
    Column("url", Text, nullable=False, comment="The normalised URL, unique."),
    Column(
        "host",
        Text,
        nullable=False,
        comment="The URL's host in lower-case ASCII (IDNA) form; the key of the per-host "
        "politeness limits.",
    ),
    Column(
        "origin_id",
        Integer,
        ForeignKey("origins.id"),
        nullable=False,
        comment="The URL's origin: its scheme, host and port.",
    ),
    Column(
        "is_internal",
        Flag,
        nullable=False,
        comment="1 for an Internal URL, 0 for an External URL.",
    ),
    Column(
        "in_scope",
        Flag,
        nullable=False,
        comment="1 when the URL is inside the Scope, so it may be followed.",
    ),
    Column(
        "crawl_depth",
        Integer,
        nullable=False,
        comment="Crawl Depth. Seeds start at 0. Sitemap files keep their index depth even "
        "when listed as Seeds.",
    ),
    Column(
        "discovered_via",
        Text,
        nullable=False,
        comment="How the URL was found: seed, or the type of the Link the Provenance rule "
        "takes, a followed one once one has reached it, a Resource Link over another type.",
        info={"values": literal_values(DiscoveredVia)},
    ),
    Column(
        "found_on_url_id",
        Integer,
        ForeignKey("urls.id"),
        comment="The URL that supplied the Link or child sitemap. NULL for Seeds unless "
        "the row records a child sitemap.",
    ),
    Column(
        "fetch_state",
        Text,
        nullable=False,
        comment="Frontier state: waiting, a response was recorded, no response, or not requested.",
        info={"values": literal_values(FetchState)},
    ),
    Column(
        "ever_processed",
        Flag,
        nullable=False,
        server_default="0",
        comment="1 once a fetched or error outcome has committed for this URL, otherwise 0.",
    ),
    Column(
        "skip_reason",
        Text,
        comment="Why a skipped URL was not requested.",
        info={"values": literal_values(SkipReason)},
    ),
    Column(
        "blocked_by_robots_txt",
        Flag,
        comment="1 when robots.txt disallows the URL for the robots user-agent token (also "
        "with --ignore-robots), 0 when it allows it; NULL when not checked.",
    ),
    Column(
        "status_code",
        Integer,
        comment="HTTP status code of the URL's own response; NULL without a response.",
    ),
    Column(
        "fetch_error",
        Text,
        comment="Why no response is recorded for the URL.",
        info={"values": literal_values(FetchError)},
    ),
    Column("fetch_error_message", Text, comment="Human-readable detail of fetch_error."),
    Column(
        "content_type",
        Text,
        comment="The Content-Type response header as received; NULL without a response or "
        "without the header.",
    ),
    Column(
        "content_encoding",
        Text,
        comment="The Content-Encoding response header as received; NULL without a response or "
        "without the header.",
    ),
    Column(
        "size_bytes",
        Integer,
        comment="The body size after content decoding; NULL without a response, for a body "
        "larger than 20 MiB, or for an unsupported coding.",
    ),
    Column(
        "transferred_bytes",
        Integer,
        comment="The body size as transferred, before decoding; NULL without a response.",
    ),
    Column(
        "response_time_ms",
        Integer,
        comment="Time from sending the request to receiving the whole body.",
    ),
    Column("redirect_location", Text, comment="The raw Location header of a 3xx response."),
    Column(
        "redirect_url_id",
        Integer,
        ForeignKey("urls.id"),
        comment="The redirect's target, resolved against the URL and normalised; NULL without a "
        "usable Location.",
    ),
    Column(
        "in_redirect_loop",
        Flag,
        comment="1 when the URL is in a redirect loop, 0 for another 3xx response; NULL without a "
        "3xx response.",
    ),
    Column(
        "attempt_count",
        Integer,
        nullable=False,
        server_default="0",
        comment="The requests made for the URL in the dispatch that recorded it, its retries "
        "included; 0 when it was not requested.",
    ),
    Column("fetched_at", Timestamp, comment="UTC time of the request."),
    Column(
        "body_truncated",
        Flag,
        comment="1 when the body, as transferred or as decoded, was larger than 20 MiB and was "
        "not read in full; NULL without a response.",
    ),
    Column(
        "parsed",
        Flag,
        nullable=False,
        comment="1 when the response was parsed and its Links were found.",
    ),
    Column(
        "parse_error",
        Text,
        comment="Why parsing failed in whole or in part: a registered extractor failed (parsed "
        "stays 1), or nothing came out of page preparation (parsed = 0).",
        info={"values": literal_values(ParseError)},
    ),
    Column("parse_error_message", Text, comment="Human-readable detail of parse_error."),
    comment="One row for each distinct normalised URL of the Crawl; the frontier is its "
    "queued rows.",
    change=20,
)
Index(
    "urls_url",
    urls.c.url,
    unique=True,
    info={
        "description": "Recording a discovered URL once (ON CONFLICT (url)), and finding one "
        "URL's row."
    },
)
Index(
    "urls_redirect_url_id",
    urls.c.redirect_url_id,
    sqlite_where=urls.c.redirect_url_id.is_not(None),
    info={
        "description": "Finding the URLs that redirect to a URL: the reverse walk of a Redirect "
        "Chain."
    },
)
Index(
    "urls_crawl_depth_id",
    urls.c.crawl_depth,
    urls.c.id,
    sqlite_where=urls.c.fetch_state == "queued",
    info={
        "description": "The frontier: the next queued URLs of the open Crawl Depth, in id order."
    },
)

origins = public_table(
    "origins",
    Column("id", Integer, primary_key=True, comment="Row id."),
    Column(
        "origin",
        Text,
        nullable=False,
        comment="Scheme, host and port, for example https://site.test, with a default port left "
        "out; unique.",
    ),
    Column(
        "host",
        Text,
        nullable=False,
        comment="The origin's host in lower-case ASCII (IDNA) form.",
    ),
    Column(
        "is_internal",
        Flag,
        nullable=False,
        comment="1 when the origin's URLs are Internal URLs.",
    ),
    Column(
        "robots_state",
        Text,
        comment="Rules applied, everything allowed, or everything disallowed or unanswered; NULL "
        "while robots.txt has not been fetched, which happens before the first URL of the "
        "origin that the Scope does not skip and the URL limit does not refuse.",
        info={"values": literal_values(RobotsState)},
    ),
    Column(
        "robots_status_code",
        Integer,
        comment="Status code of the final robots.txt response; NULL without a response.",
    ),
    Column(
        "robots_fetch_error",
        Text,
        comment="Why the robots.txt request got no HTTP response; NULL when it got one, or "
        "while robots.txt has not been fetched.",
        info={"values": literal_values(FetchError)},
    ),
    Column(
        "robots_fetch_error_message",
        Text,
        comment="Human-readable detail of robots_fetch_error.",
    ),
    Column("robots_fetched_at", Timestamp, comment="UTC time robots.txt was last fetched."),
    Column("robots_txt", Text, comment="The robots.txt body as parsed, up to 512,000 bytes."),
    Column(
        "robots_crawl_delay_ms",
        Integer,
        comment="The Crawl-delay for the robots user-agent token; recorded, not applied.",
    ),
    Column(
        "robots_sitemaps",
        Json,
        comment="JSON array of the Sitemap: URLs in robots.txt; NULL while robots.txt has not "
        "been fetched.",
    ),
    Column(
        "http_version",
        Text,
        comment="The origin's offered HTTP capability, selected by a dedicated ALPN probe for "
        "HTTPS. Plain HTTP origins use http_1_1. Crawler requests use HTTP/1.1.",
        info={"values": literal_values(HttpVersion)},
    ),
    comment="One row for each origin of a URL that the Crawl recorded.",
    change=20,
)
Index(
    "origins_origin",
    origins.c.origin,
    unique=True,
    info={
        "description": "Recording an origin once (ON CONFLICT (origin)), and finding an "
        "origin's row."
    },
)

response_headers = public_table(
    "response_headers",
    Column(
        "url_id",
        Integer,
        ForeignKey("urls.id"),
        primary_key=True,
        comment="The URL whose response the headers are.",
    ),
    Column(
        "headers",
        Json,
        nullable=False,
        comment="JSON array of [name, value] pairs in the order and letter case they were "
        "received; cookie values are ***.",
    ),
    comment="The response headers of each URL whose last attempt got a response.",
    change=22,
)

pages = public_table(
    "pages",
    Column(
        "url_id",
        Integer,
        ForeignKey("urls.id"),
        primary_key=True,
        autoincrement=False,
        comment="The Page's URL.",
    ),
    Column(
        "address",
        Text,
        nullable=False,
        comment="The Page's URL for display: url_encoded_address with the host in Unicode and "
        "every percent-encoded UTF-8 sequence of a non-ASCII character decoded; percent-encoded "
        "ASCII characters stay encoded, and so do characters of the Unicode categories Cc, Cf, "
        "Zs, Zl and Zp.",
    ),
    Column(
        "url_encoded_address",
        Text,
        nullable=False,
        comment="The Page's URL as the Crawl requested it, equal to urls.url: the host in IDNA "
        "(punycode) form and every non-ASCII character percent-encoded as UTF-8.",
    ),
    Column(
        "url_path",
        Text,
        nullable=False,
        comment="The path of address: from the first / after the host up to the first ?, or to "
        "the end.",
    ),
    Column(
        "url_query",
        Text,
        comment="The query of address: the text after the first ?; NULL when address has no ?, "
        "and the empty string when nothing follows it.",
    ),
    Column(
        "content_type",
        Text,
        nullable=False,
        comment="The Content-Type response header as received, equal to urls.content_type.",
    ),
    Column(
        "status_code",
        Integer,
        nullable=False,
        comment="The HTTP status code of the Page's own response, equal to urls.status_code.",
    ),
    Column(
        "status",
        Text,
        comment="The reason phrase the server sent; when it sent none, the phrase that the IANA "
        "HTTP Status Code Registry gives the status code; NULL when the registry gives none.",
    ),
    Column(
        "indexability",
        Text,
        nullable=False,
        comment="Indexable means no exclusion was observed. It does not guarantee a complete "
        "document. HTTP 204 and 205 have no content, 206 is partial and 304 has no body.",
        info={"values": literal_values(Indexability)},
    ),
    Column(
        "indexability_status",
        Text,
        comment="The first reason in the Indexability order that makes the Page non_indexable: "
        "robots.txt, then the status class, then noindex, then a refresh redirect, then a "
        "canonical to another URL; NULL when the Page is indexable.",
        info={"values": literal_values(IndexabilityStatus)},
    ),
    Column(
        "response_time_ms",
        Integer,
        nullable=False,
        comment="Time from sending the request to receiving the whole body, equal to "
        "urls.response_time_ms.",
    ),
    Column(
        "last_modified",
        Timestamp,
        comment="The first Last-Modified response header as a UTC time, read as an HTTP-date or "
        "another Internet Message Format date; NULL when absent, another text or a leap second.",
    ),
    Column(
        "redirect_url",
        Text,
        comment="The URL the Page redirects to. For an HTTP redirect or HTTP Refresh, this is "
        "the target of the 3xx response or Refresh header. "
        "For meta refresh after successful Page extraction, the first declaration "
        "must contain a URL reference. "
        "The first resolved meta refresh Link supplies the target, which can come "
        "from a later declaration if the first reference cannot be resolved. "
        "If the Page extractor fails (urls.parse_error is extractor_error), "
        "meta_refresh is NULL and the first discovered meta refresh Link can supply redirect_url. "
        "NULL when there is no redirect or the HTTP redirect has no target. "
        "A Refresh to the Page's own URL is no redirect.",
    ),
    Column(
        "redirect_type",
        Text,
        comment="How the Page redirects. A 3xx response except 304 gives http_redirect, even when "
        "redirect_url is NULL. NULL when the Page does not redirect. "
        "javascript_redirect is filled from v1.1.",
        info={"values": literal_values(RedirectType)},
    ),
    Column(
        "set_cookie_count",
        Integer,
        nullable=False,
        comment="The number of Set-Cookie headers of the Page's response, equal to its rows in "
        "cookies.",
    ),
    Column(
        "js_cookie_count",
        Integer,
        comment="Filled from v1.1. The number of cookies the Page's scripts set, measured with "
        "JavaScript rendering.",
    ),
    Column(
        "http_version",
        Text,
        comment="Filled from v0.2. The offered HTTP capability of the Page's origin, "
        "equal to origins.http_version.",
        info={"values": literal_values(HttpVersion)},
    ),
    Column(
        "crawl_timestamp",
        Timestamp,
        nullable=False,
        comment="The UTC time of the Page's request, equal to urls.fetched_at.",
    ),
    Column(
        "title_1",
        Text,
        comment="The text of the Page's first title element without an svg, math or noscript "
        "ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed "
        "or its Page extractor failed.",
    ),
    Column(
        "title_1_length",
        Integer,
        comment="The length of title_1 in Unicode code points; NULL exactly when title_1 is.",
    ),
    Column(
        "title_1_width_px",
        Integer,
        comment="Filled from v0.2. The width of title_1 in Arial regular at 20 px, in pixels.",
    ),
    Column(
        "title_2",
        Text,
        comment="The text of the Page's second title element without an svg, math or noscript "
        "ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed "
        "or its Page extractor failed.",
    ),
    Column(
        "title_2_length",
        Integer,
        comment="The length of title_2 in Unicode code points; NULL exactly when title_2 is.",
    ),
    Column(
        "title_2_width_px",
        Integer,
        comment="Filled from v0.2. The width of title_2 in Arial regular at 20 px, in pixels.",
    ),
    Column(
        "title_count",
        Integer,
        comment="The number of title elements without an svg, math or noscript ancestor; NULL "
        "when the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "meta_description_1",
        Text,
        comment="The content of the Page's first meta description, whitespace-normalised, the "
        "empty string for one without content; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "meta_description_1_length",
        Integer,
        comment="The length of meta_description_1 in Unicode code points; NULL exactly when "
        "meta_description_1 is.",
    ),
    Column(
        "meta_description_1_width_px",
        Integer,
        comment="The estimated width of meta_description_1 in pixels at 14 px, using Liberation "
        "Sans Regular advances. NULL when absent or not measured.",
    ),
    Column(
        "meta_description_2",
        Text,
        comment="The content of the Page's second meta description, whitespace-normalised, the "
        "empty string for one without content; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "meta_description_2_length",
        Integer,
        comment="The length of meta_description_2 in Unicode code points; NULL exactly when "
        "meta_description_2 is.",
    ),
    Column(
        "meta_description_2_width_px",
        Integer,
        comment="Filled from v0.2. The width of meta_description_2 in Arial regular at 14 px, in "
        "pixels.",
    ),
    Column(
        "meta_description_count",
        Integer,
        comment="The number of meta elements named description without an svg, math or "
        "noscript ancestor; NULL when the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "meta_keywords_1",
        Text,
        comment="The content of the Page's first meta keywords element, whitespace-normalised, "
        "the empty string for one without content; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "meta_keywords_1_length",
        Integer,
        comment="The length of meta_keywords_1 in Unicode code points; NULL exactly when "
        "meta_keywords_1 is.",
    ),
    Column(
        "h1_1",
        Text,
        comment="The text of the Page's first h1 element without an svg, math or noscript "
        "ancestor, whitespace-normalised; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "h1_1_length",
        Integer,
        comment="The length of h1_1 in Unicode code points; NULL exactly when h1_1 is.",
    ),
    Column(
        "h1_2",
        Text,
        comment="The text of the Page's second h1 element without an svg, math or noscript "
        "ancestor, whitespace-normalised; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "h1_2_length",
        Integer,
        comment="The length of h1_2 in Unicode code points; NULL exactly when h1_2 is.",
    ),
    Column(
        "h1_count",
        Integer,
        comment="The number of h1 elements without an svg, math or noscript ancestor; NULL when "
        "the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "h2_1",
        Text,
        comment="The text of the Page's first h2 element without an svg, math or noscript "
        "ancestor, whitespace-normalised; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "h2_1_length",
        Integer,
        comment="The length of h2_1 in Unicode code points; NULL exactly when h2_1 is.",
    ),
    Column(
        "h2_2",
        Text,
        comment="The text of the Page's second h2 element without an svg, math or noscript "
        "ancestor, whitespace-normalised; NULL without one, or when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "h2_2_length",
        Integer,
        comment="The length of h2_2 in Unicode code points; NULL exactly when h2_2 is.",
    ),
    Column(
        "h2_count",
        Integer,
        comment="The number of h2 elements without an svg, math or noscript ancestor; NULL when "
        "the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "meta_robots",
        Text,
        comment="The content of every meta element named robots, in document order, as the "
        "robots directives parser normalises and joins them; NULL without one, or when the Page "
        "is not analysed.",
    ),
    Column(
        "meta_robots_noindex",
        Flag,
        comment="1 when the robots directives parser reads noindex in meta_robots; NULL when "
        "the Page is not analysed.",
    ),
    Column(
        "meta_robots_nofollow",
        Flag,
        comment="1 when the robots directives parser reads nofollow in meta_robots; NULL when "
        "the Page is not analysed.",
    ),
    Column(
        "x_robots_tag",
        Text,
        comment="The values of every X-Robots-Tag response header, in the order received, as the "
        "robots directives parser normalises and joins them; NULL without one.",
    ),
    Column(
        "x_robots_tag_noindex",
        Flag,
        comment="1 when the robots directives parser reads noindex in x_robots_tag for the "
        "robots user-agent token.",
    ),
    Column(
        "x_robots_tag_nofollow",
        Flag,
        comment="1 when the robots directives parser reads nofollow in x_robots_tag for the "
        "robots user-agent token.",
    ),
    Column(
        "meta_refresh",
        Text,
        comment="The content of the first meta element whose http-equiv is refresh, "
        "whitespace-normalised; NULL without one, or when the Page is not analysed or its Page "
        "extractor failed.",
    ),
    Column(
        "canonical_url",
        Text,
        comment="The URL that every canonical declaration resolves to, when they resolve to one "
        "URL; NULL without a declaration, when they disagree, or when the Page is not "
        "analysed.",
    ),
    Column(
        "canonical_link_element_1",
        Text,
        comment="The resolved URL of the first canonical link element in head; NULL without "
        "one, or when the Page is not analysed.",
    ),
    Column(
        "canonical_link_element_2",
        Text,
        comment="The resolved URL of the second canonical link element in head; NULL without "
        "one, or when the Page is not analysed.",
    ),
    Column(
        "http_canonical",
        Text,
        comment="The resolved URL of the first canonical Link header entry; NULL without one, or "
        "when the Page is not analysed.",
    ),
    Column(
        "canonical_count",
        Integer,
        comment="The number of canonical declarations: canonical link elements in head and "
        "canonical Link header entries; NULL when the Page is not analysed.",
    ),
    Column(
        "canonical_relative",
        Flag,
        comment="1 when the href of a canonical link element in head, after the leading control "
        "characters and spaces that the URL parser removes, does not start with http: or "
        "https:, compared case-insensitively; NULL when the Page is not analysed.",
    ),
    Column(
        "rel_next_1",
        Text,
        comment="The target of the first pagination link element of the HTML whose rel names "
        "next; NULL without one, or when the Page is not analysed.",
    ),
    Column(
        "rel_prev_1",
        Text,
        comment="The target of the first pagination link element of the HTML whose rel names "
        "prev or previous; NULL without one, or when the Page is not analysed.",
    ),
    Column(
        "http_rel_next_1",
        Text,
        comment="The target of the first pagination Link header entry whose rel names next; "
        "NULL without one, or when the Page is not analysed.",
    ),
    Column(
        "http_rel_prev_1",
        Text,
        comment="The target of the first pagination Link header entry whose rel names prev or "
        "previous; NULL without one, or when the Page is not analysed.",
    ),
    Column(
        "amphtml_link_element",
        Text,
        comment="The target of the first amphtml link element; NULL without one, or when the "
        "Page is not analysed.",
    ),
    Column(
        "mobile_alternate_link",
        Text,
        comment="The target of the first link element whose rel is alternate with a media "
        "attribute and no hreflang; NULL without one, or when the Page is not analysed.",
    ),
    Column(
        "size_bytes",
        Integer,
        comment="The Page's body size after content decoding, equal to urls.size_bytes; NULL "
        "for a body larger than 20 MiB, or for an unsupported coding.",
    ),
    Column(
        "transferred_bytes",
        Integer,
        comment="The Page's body size as transferred, before decoding, equal to "
        "urls.transferred_bytes.",
    ),
    Column(
        "content_encoding",
        Text,
        comment="The Content-Encoding header of the Page's response as received, equal to "
        "urls.content_encoding; NULL without the header.",
    ),
    Column(
        "word_count",
        Integer,
        comment="The number of words in the Content Area text; NULL when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "sentence_count",
        Integer,
        comment="The number of sentences in the Content Area text; NULL when the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "average_words_per_sentence",
        REAL,
        comment="word_count divided by sentence_count, rounded half up to 2 decimals; NULL when "
        "sentence_count is 0, or the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "syllable_count",
        Integer,
        comment="Filled from v0.2. The number of syllables in the Content Area's words, by the "
        "rules of the Page's readability language: the lower-cased primary subtag of "
        "declared_language, one of en, de, es, fr, nl, pt and ru; NULL for a Page without "
        "one.",
    ),
    Column(
        "flesch_reading_ease",
        REAL,
        comment="Filled from v0.2. The Flesch Reading Ease of the Content Area text, by the "
        "formula of the Page's readability language (see syllable_count), rounded to 1 "
        "decimal; NULL for a Page without one or without words.",
    ),
    Column(
        "readability",
        Text,
        comment="Filled from v0.2. The band of flesch_reading_ease.",
        info={"values": literal_values(Readability)},
    ),
    Column(
        "text_ratio_pct",
        REAL,
        comment="100 times the length of the normalised text of body, without Content Area "
        "exclusions, divided by the decoded HTML document's length in characters, rounded "
        "half up to 2 decimals; NULL when the document is empty, or the Page is not "
        "analysed or its Page extractor failed.",
    ),
    Column(
        "declared_language",
        Text,
        comment="The lang attribute of the root html element, trimmed: the empty string when it "
        "has no value; NULL when it is absent, or the Page is not analysed or its Page "
        "extractor failed.",
    ),
    Column(
        "detected_language",
        Text,
        comment="Filled from v0.2. The ISO 639-1 code of the language detected from the Content "
        "Area text when the Crawl was started with --detect-language or [crawl] "
        "detect_language; NULL otherwise, or when that text has no words.",
    ),
    Column(
        "content_hash",
        Text,
        comment="The SHA-256, as lowercase hex, of the normalised Content Area text as UTF-8, "
        "with no Unicode normalisation: Pages with the same value are Exact Duplicates; NULL "
        "when word_count is 0, or the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "closest_similarity_pct",
        REAL,
        comment="Filled from v0.3. The similarity of the Page's Content Area to that of the most "
        "similar other Page, in percent.",
    ),
    Column(
        "near_duplicate_count",
        Integer,
        comment="Filled from v0.3. The number of other Pages that are Near-Duplicates of this "
        "Page.",
    ),
    Column(
        "crawl_depth",
        Integer,
        nullable=False,
        comment="Crawl Depth, equal to urls.crawl_depth: 0 for Seeds.",
    ),
    Column(
        "folder_depth",
        Integer,
        nullable=False,
        comment="The number of non-empty segments in the path of address; the query is "
        "ignored, and an escaped / (%2F) stays inside its segment.",
    ),
    Column(
        "link_score",
        REAL,
        comment="Filled from v0.2. The Link Score: a 0 to 100 measure of the Page's internal link "
        "authority, from the Links between Internal URLs.",
    ),
    Column(
        "inlinks",
        Integer,
        comment="Derived: the hyperlinks from Pages to this Page, self-links left out; NULL "
        "until the post-crawl passes have run.",
    ),
    Column(
        "unique_inlinks",
        Integer,
        comment="Derived: the distinct Pages whose hyperlinks reach this Page, itself left out; "
        "NULL until the post-crawl passes have run.",
    ),
    Column(
        "unique_js_inlinks",
        Integer,
        comment="Filled from v1.1. The distinct source Pages of the hyperlinks to this Page "
        "whose links.html_source is rendered, the Page itself left out.",
    ),
    Column(
        "linking_pages_pct",
        REAL,
        comment="Derived: 100 times the distinct Pages with status 200 that link to this Page, "
        "divided by the Pages with status 200, rounded half up to 2 decimals; NULL "
        "until the post-crawl passes have run, or when no Page has status 200.",
    ),
    Column(
        "outlinks",
        Integer,
        comment="The Page's hyperlinks to Internal URLs, self-links left out; NULL when the "
        "Page is not analysed.",
    ),
    Column(
        "unique_outlinks",
        Integer,
        comment="The distinct Internal targets of the Page's hyperlinks, itself left out; NULL "
        "when the Page is not analysed.",
    ),
    Column(
        "unique_js_outlinks",
        Integer,
        comment="Filled from v1.1. The distinct Internal targets of the Page's hyperlinks whose "
        "links.html_source is rendered, the Page itself left out.",
    ),
    Column(
        "external_outlinks",
        Integer,
        comment="The Page's hyperlinks to External URLs; NULL when the Page is not analysed.",
    ),
    Column(
        "unique_external_outlinks",
        Integer,
        comment="The distinct External targets of the Page's hyperlinks; NULL when the Page is "
        "not analysed.",
    ),
    Column(
        "jsonld_item_count",
        Integer,
        comment="The number of JSON-LD items in the application/ld+json scripts: each top-level "
        "object, of a script or of a top-level array, or instead the content of its @graph, an "
        "array of objects or one object; NULL when the Page is not analysed or its Page "
        "extractor failed.",
    ),
    Column(
        "microdata_item_count",
        Integer,
        comment="The number of top-level Microdata items: elements with itemscope and no "
        "itemprop; NULL when the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "jsonld_parse_error_count",
        Integer,
        comment="The number of application/ld+json scripts that are not valid JSON, or nest more "
        "than 1024 levels deep; NULL when the Page is not analysed or its Page extractor "
        "failed.",
    ),
    Column(
        "structured_data_types",
        Json,
        comment="JSON array of the distinct types of the counted items, from @type and itemtype "
        "without a leading http://schema.org/ or https://schema.org/, sorted by code point: [] "
        "when there are none; NULL when the Page is not analysed or its Page extractor failed.",
    ),
    Column(
        "structured_data_error_count",
        Integer,
        comment="Filled from v0.3. The number of validation errors in the Page's structured data.",
    ),
    Column(
        "structured_data_warning_count",
        Integer,
        comment="Filled from v0.3. The number of validation warnings in the Page's structured "
        "data.",
    ),
    comment="One row for each Page of the Crawl: an Internal URL in the Scope whose response is "
    "an HTML document, whatever its status code.",
    change=30,
)
Index(
    "pages_address",
    pages.c.address,
    unique=True,
    info={
        "description": "Finding a Page by its display address, and the tie-breaker of keyset "
        "paging over Pages."
    },
)

cookies = public_table(
    "cookies",
    Column(
        "url_id",
        Integer,
        ForeignKey("urls.id"),
        primary_key=True,
        autoincrement=False,
        comment="The Page whose response set the cookie.",
    ),
    Column(
        "ordinal",
        Integer,
        primary_key=True,
        autoincrement=False,
        comment="The header's position among the response's Set-Cookie headers, from 1.",
    ),
    Column(
        "name",
        Text,
        nullable=False,
        comment="The text before the header's first =, trimmed; the empty string when its first "
        "part has no =.",
    ),
    Column(
        "domain",
        Text,
        comment="The Domain attribute, lowercased, without a leading dot; NULL when absent, "
        "empty, or neither a host name nor an IP address.",
    ),
    Column(
        "path",
        Text,
        comment="The Path attribute, trimmed, as sent; NULL when absent, when it does not "
        "start with /, which RFC 6265 reads as the default path, or when it holds a comma, "
        "which only a header that a proxy folded gives it.",
    ),
    Column(
        "expires",
        Timestamp,
        comment="The Expires attribute as a UTC time, a two-digit year read as RFC 6265 reads "
        "it; NULL when absent or invalid.",
    ),
    Column(
        "max_age",
        Integer,
        comment="The Max-Age attribute, in seconds; NULL when absent or not an optional - "
        "followed by digits; a value beyond a 64-bit INTEGER is clamped to its bound.",
    ),
    Column("secure", Flag, nullable=False, comment="1 when the Secure attribute is present."),
    Column("http_only", Flag, nullable=False, comment="1 when the HttpOnly attribute is present."),
    Column(
        "partitioned", Flag, nullable=False, comment="1 when the Partitioned attribute is present."
    ),
    Column(
        "same_site",
        Text,
        comment="The SameSite attribute, lowercased; NULL when absent or another value.",
        info={"values": literal_values(SameSite)},
    ),
    comment="One row for each Set-Cookie header of a Page's response, with the cookie's name and "
    "attributes, never its value.",
    change=30,
    without_rowid=True,
)

# A bounded snapshot of redirect responses excluded when the Seed's Redirect Chain stops early.
# Separate MetaData keeps these tables out of both schema reporting and initial Crawl creation.
_SEED_CHAIN_METADATA = MetaData()


def _seed_snapshot(public: Table) -> Table:
    # Copy the stored values directly, including fields absent from urls and response_headers.
    return Table(
        f"_seed_chain_{public.name}",
        _SEED_CHAIN_METADATA,
        *(Column(field.name, field.type) for field in public.c),
    )


seed_chain_pages = _seed_snapshot(pages)
seed_chain_cookies = _seed_snapshot(cookies)

# A file can be listed as a Seed or lose its index parent to a shorter redirect.
# Save only those overlaps while the Crawl can still discover more files.
_OVERLAP_COLUMNS = (
    Column("url_id", Integer, primary_key=True, autoincrement=False),
    Column("listed", Flag, nullable=False),
)
sitemap_overlaps = Table(
    "_sitemap_overlaps",
    MetaData(),
    *_OVERLAP_COLUMNS,
    *_checks("_sitemap_overlaps", _OVERLAP_COLUMNS),
    sqlite_strict=True,
)

links = public_table(
    "links",
    Column(
        "source_url_id",
        Integer,
        ForeignKey("urls.id"),
        primary_key=True,
        autoincrement=False,
        comment="The URL whose response contains the Link.",
    ),
    Column(
        "ordinal",
        Integer,
        primary_key=True,
        autoincrement=False,
        comment="The Link's position in that response, from 1: header Links first in the order "
        "received, then the document's in document order, as the Crawl's Link discovery "
        "numbers them.",
    ),
    Column(
        "target_url_id",
        Integer,
        ForeignKey("urls.id"),
        nullable=False,
        comment="The URL of the Link's normalised target.",
    ),
    Column(
        "type",
        Text,
        nullable=False,
        comment="The Link type.",
        info={"values": literal_values(LinkType)},
    ),
    Column(
        "declared_in",
        Text,
        nullable=False,
        comment="Where the Link was declared: in the document's head or body as the parser "
        "builds them, or in a response header.",
        info={"values": literal_values(DeclaredIn)},
    ),
    Column(
        "element",
        Text,
        comment="The HTML element the Link came from; NULL for a header Link.",
        info={"values": literal_values(LinkElement)},
    ),
    Column(
        "attribute",
        Text,
        comment="The attribute the Link came from, such as src or srcset of an img; NULL for "
        "a header Link.",
        info={"values": literal_values(LinkAttribute)},
    ),
    Column(
        "anchor_text",
        Text,
        comment="For a hyperlink, the normalised text of its element, or when that is empty the "
        "alt texts of the img elements inside it, joined with a space; for an area, its alt; "
        "NULL for other types, or when the Page's Link extractor failed.",
    ),
    Column(
        "alt_text",
        Text,
        comment="For an image Link from an img element, its alt attribute, normalised: the "
        "empty string when it has no value; NULL when it is absent, for other Links, or when "
        "the Page's Link extractor failed.",
    ),
    Column(
        "rel",
        Text,
        comment="The Link's rel tokens, ASCII-lowercased, joined with single spaces; NULL without "
        "any.",
    ),
    Column("rel_nofollow", Flag, nullable=False, comment="1 when rel holds nofollow."),
    Column("rel_ugc", Flag, nullable=False, comment="1 when rel holds ugc."),
    Column("rel_sponsored", Flag, nullable=False, comment="1 when rel holds sponsored."),
    Column(
        "followed",
        Flag,
        nullable=False,
        comment="1 when the Crawl requests the target through this Link, by the Crawl's follow "
        "rule (the Link type, and the Link's and the Page's nofollow, which --follow-nofollow "
        "lifts), a Resource such as an img target included; robots.txt, the Scope and "
        "--max-depth play no part. 0 otherwise.",
    ),
    Column(
        "hreflang",
        Text,
        comment="For a hreflang Link, the trimmed hreflang of its element, or the hreflang "
        "parameter of its Link header; NULL for other Links, and for a Link of the HTML when the "
        "Page's Link extractor failed.",
    ),
    Column(
        "media",
        Text,
        comment="For a mobile_alternate Link, the trimmed media of its element; NULL for other "
        "Links, or when the Page's Link extractor failed.",
    ),
    Column(
        "link_position",
        Text,
        comment="Where on the Page the Link is: head for a Link the parser places in head; "
        "otherwise from the nearest enclosing nav (navigation), header, footer or aside "
        "(sidebar), and content without one, a Link from a noscript's content taking the "
        "noscript's place; NULL for a header Link, or when the Page's Link extractor failed.",
        info={"values": literal_values(LinkPosition)},
    ),
    Column(
        "html_source",
        Text,
        comment="Filled from v1.1. Whether the Link came from the raw or the rendered HTML, "
        "measured with JavaScript rendering.",
        info={"values": literal_values(HtmlSource)},
    ),
    comment="One row for each Link the Crawl discovered in a response: in an analysed Page's "
    "HTML, or in the Link and Refresh headers of an in-Scope 2xx response.",
    change=30,
    without_rowid=True,
)
Index(
    "links_target_type",
    links.c.target_url_id,
    links.c.type,
    info={"description": "The inlinks of a URL, optionally restricted to one Link type."},
)

page_sources = public_table(
    "page_sources",
    Column(
        "url_id",
        Integer,
        ForeignKey("urls.id"),
        primary_key=True,
        autoincrement=False,
        comment="The Page whose HTML this is.",
    ),
    Column(
        "encoding",
        Text,
        nullable=False,
        comment="The character encoding the Page was decoded with, as the lower-case Encoding "
        "Standard name that a browser's TextDecoder reports, such as windows-1251.",
    ),
    Column(
        "html",
        LargeBinary,
        nullable=False,
        comment="The response body after content decoding, as one zstd frame.",
    ),
    comment="Filled from v0.2. The HTML of each Page of a Crawl started with HTML storage on; "
    "empty otherwise.",
    change=30,
)

rules = public_table(
    "rules",
    Column(
        "id",
        Text,
        primary_key=True,
        comment=f"The Rule id, as typed in {COMMAND_NAME} rules show and {SETTINGS_FILE_NAME}.",
    ),
    Column(
        "category",
        Text,
        nullable=False,
        comment="The Rule's category.",
        info={"values": literal_values(RuleCategory)},
    ),
    Column(
        "issue_type",
        Text,
        nullable=False,
        comment="The Issue Type of the Rule's Issues.",
        info={"values": literal_values(IssueType)},
    ),
    Column(
        "priority",
        Text,
        nullable=False,
        comment="The Priority of the Rule's Issues.",
        info={"values": literal_values(Priority)},
    ),
    Column(
        "applies_to",
        Text,
        nullable=False,
        comment="The population the Rule is evaluated over.",
        info={"values": literal_values(AppliesTo)},
    ),
    Column(
        "enabled",
        Flag,
        nullable=False,
        comment="1 when the Rule is enabled in the configuration recorded at Crawl creation.",
    ),
    Column(
        "thresholds",
        Json(wide_integers=True),
        nullable=False,
        comment="The effective thresholds as integer values. An empty object for a Rule "
        "without thresholds.",
    ),
    Column("description", Text, nullable=False, comment="What the Rule checks."),
    Column("why_it_matters", Text, nullable=False, comment="Why its Issues matter."),
    Column("how_to_fix", Text, nullable=False, comment="How to fix its Issues."),
    Column(
        "reproduce_sql",
        Text,
        nullable=False,
        comment="The Rule's read-only SELECT over this Crawl, returning its Affected URLs "
        "as url_id and detail.",
    ),
    comment="One row for each Rule in the catalogue, with its configuration at Crawl creation.",
    change=40,
)

affected_urls = public_table(
    "affected_urls",
    Column(
        "rule_id",
        Text,
        ForeignKey("rules.id"),
        primary_key=True,
        comment="The Rule that fired.",
    ),
    Column(
        "url_id",
        Integer,
        ForeignKey("urls.id"),
        primary_key=True,
        autoincrement=False,
        comment="The Affected URL.",
    ),
    Column(
        "detail",
        Json,
        comment="Measured values as an object with the keys listed for the Rule, or NULL "
        "when the Rule lists none.",
    ),
    comment="One row per Rule and Affected URL from the last post-crawl pass.",
    change=40,
    without_rowid=True,
)

Index(
    "affected_urls_url_id",
    affected_urls.c.url_id,
    info={"description": "The Issues of one URL and the Health Score's count of affected Pages."},
)

issues = public_view(
    "issues",
    Column(
        "rule_id",
        Text,
        nullable=False,
        comment="The Rule that fired.",
        info={"references": "rules.id"},
    ),
    Column(
        "category", Text, nullable=False, comment="The Rule's category.", info=rules.c.category.info
    ),
    Column(
        "issue_type",
        Text,
        nullable=False,
        comment="The Issue Type of the Rule's Issues.",
        info=rules.c.issue_type.info,
    ),
    Column(
        "priority",
        Text,
        nullable=False,
        comment="The Priority of the Rule's Issues.",
        info=rules.c.priority.info,
    ),
    Column(
        "affected_count",
        Integer,
        nullable=False,
        comment="The number of the Rule's rows in affected_urls.",
    ),
    # Grouped by the primary key's prefix, so the count reads affected_urls in key order.
    query=select(
        rules.c.id.label("rule_id"),
        rules.c.category,
        rules.c.issue_type,
        rules.c.priority,
        func.count().label("affected_count"),
    )
    .join_from(affected_urls, rules, affected_urls.c.rule_id == rules.c.id)
    .group_by(affected_urls.c.rule_id),
    comment="One row per Rule with at least one Affected URL in the last post-crawl pass.",
    change=40,
)
