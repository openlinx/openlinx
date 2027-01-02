"""Build replay-safe units for the URL frontier and each URL's recorded outcome."""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from itertools import batched
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Connection,
    CursorResult,
    Insert,
    Update,
    and_,
    bindparam,
    case,
    delete,
    exists,
    false,
    func,
    inspect,
    literal_column,
    null,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.sqlite import Insert as SQLiteInsert
from sqlalchemy.dialects.sqlite import insert

from openlinx.crawl.urls import NormalizedUrl, Seed, url_host, url_origin
from openlinx.store.origins import ORIGIN_ID, origin_rows, record_origins
from openlinx.store.pages import promote_seed_pages
from openlinx.store.records import (
    RESOURCE_LINK_TYPES,
    DiscoverySkipReason,
    ErroredUrl,
    FetchedUrl,
    FetchState,
    NewUrl,
    Provenance,
    QueuedUrl,
    Reclassified,
    Recording,
    RedirectFailure,
    SkippedUrl,
    UrlCounts,
    UrlTally,
)
from openlinx.store.redirects import (
    chain_via,
    link_redirect,
    redirect_chain,
    redirect_waits,
    set_redirect_wait,
)
from openlinx.store.rows import write_rows
from openlinx.store.schema import literal_values, one_of, origins, seeds, sitemap_overlaps, urls
from openlinx.store.sitemap_roles import admit_children, list_files, remember_index

# True once it recorded the URL's outcome; a skip that a lowering or a raise overtook
# records nothing, and the URL is decided again.
type UrlUnit = Callable[[Connection], Recording]


# A URL of a Seed's Redirect Chain: its id and URL, in the chain's order.
type SeedChainUrls = tuple[tuple[int, NormalizedUrl], ...]

# Built once: units run once per URL (017-speed-up-crawl-writer D9).
# Each row binds its origin, whose row the unit records first.
_INSERT = insert(urls).values(origin_id=ORIGIN_ID)


_INSERT_URL = _INSERT.on_conflict_do_nothing(index_elements=[urls.c.url])
# A file that succeeds on Resume may list a URL already seen through a Link.
# Promote it without discarding a response or undoing a robots.txt decision.
_LINK_REQUEUES = one_of(urls.c.skip_reason, sorted(literal_values(DiscoverySkipReason)))
_SITEMAP_REQUEUES = one_of(
    urls.c.skip_reason,
    [*sorted(literal_values(DiscoverySkipReason)), "max_depth", "external_not_checked"],
)
_INSERT_LISTED = _INSERT.on_conflict_do_update(
    index_elements=[urls.c.url],
    set_={
        "fetch_state": case((_SITEMAP_REQUEUES, "queued"), else_=urls.c.fetch_state),
        "skip_reason": case((_SITEMAP_REQUEUES, null()), else_=urls.c.skip_reason),
        "crawl_depth": 0,
        "discovered_via": "xml_sitemap",
        "found_on_url_id": null(),
    },
    where=~one_of(urls.c.discovered_via, ("sitemap_input", "sitemap_index", "xml_sitemap")),
).returning(urls.c.url, urls.c.fetch_state, urls.c.id)
_LAST_POSITION = select(func.max(seeds.c.position))
_INSERT_SEED = insert(seeds)
# A row that dispatch decides again when a better Link reaches it.
_DECIDED_AGAIN = (urls.c.fetch_state == literal_column("'queued'")) | (
    urls.c.skip_reason == literal_column("'max_depth'")
)
_RESOURCE_TYPES = sorted(RESOURCE_LINK_TYPES)


def _discovered_upsert(
    statement: SQLiteInsert,
    raises_priority: ColumnElement[bool],
    *,
    requeues: ColumnElement[bool] = _LINK_REQUEUES,
) -> Insert:
    """Requeue unfollowed discoveries and let dispatch decide a shorter or raised path again."""
    incoming = statement.excluded
    return statement.on_conflict_do_update(
        index_elements=[urls.c.url],
        set_={
            "fetch_state": incoming.fetch_state,
            "skip_reason": null(),
            "crawl_depth": incoming.crawl_depth,
            "discovered_via": incoming.discovered_via,
            "found_on_url_id": incoming.found_on_url_id,
        },
        where=or_(
            requeues,
            _DECIDED_AGAIN & (urls.c.crawl_depth > incoming.crawl_depth),
            _DECIDED_AGAIN
            & raises_priority
            & ~one_of(urls.c.discovered_via, _RESOURCE_TYPES)
            & (urls.c.crawl_depth >= incoming.crawl_depth),
        )
        & (incoming.fetch_state == literal_column("'queued'")),
    ).returning(urls.c.url, urls.c.fetch_state)


_INSERT_DISCOVERED_RETURNING = _discovered_upsert(
    _INSERT, one_of(_INSERT.excluded.discovered_via, _RESOURCE_TYPES)
)
# A Page's depth limit and external Link policy do not apply to a child file.
_INSERT_CHILD_RETURNING = _discovered_upsert(_INSERT, false(), requeues=_SITEMAP_REQUEUES)
# A Resource's redirect raises a target first reached by another Link. Keep the provenance
# and hop count for a target already reached by a Redirect Chain at the same depth.
_INSERT_RESOURCE_REDIRECT_RETURNING = _discovered_upsert(
    _INSERT, urls.c.discovered_via != literal_column("'redirect'")
)
_URL_ID = select(urls.c.id).where(urls.c.url == bindparam("url"))
_SEED_HOP = select(urls.c.id, urls.c.url, urls.c.redirect_url_id).where(
    urls.c.url == bindparam("url")
)
_HOP = select(urls.c.id, urls.c.url, urls.c.redirect_url_id).where(urls.c.id == bindparam("url_id"))
_DEPTH = select(urls.c.crawl_depth).where(urls.c.id == bindparam("url_id"))
# Bound names differ from the columns: SQLAlchemy keeps a column's own name for its SET value.
_URL_ROW = update(urls).where(urls.c.id == bindparam("url_id"))
_RECLASSIFIED = _URL_ROW.values(is_internal=bindparam("internal"), in_scope=bindparam("scoped"))
_ORIGIN_OF_URL = select(urls.c.origin_id).where(urls.c.id == bindparam("url_id")).scalar_subquery()
_RECLASSIFIED_ORIGIN = (
    update(origins)
    .where(
        origins.c.id == _ORIGIN_OF_URL,
        origins.c.is_internal.is_distinct_from(bindparam("internal")),
    )
    .values(is_internal=bindparam("internal"))
)
_AT_THE_DISPATCHED_DEPTH = urls.c.crawl_depth == bindparam("dispatched_depth")
# What the dispatch acted on, unless a late check lowered the URL meanwhile.
_WRITE_BACK = {
    "discovered_via": case(
        (_AT_THE_DISPATCHED_DEPTH, bindparam("dispatched_via")), else_=urls.c.discovered_via
    ),
    "found_on_url_id": case(
        (_AT_THE_DISPATCHED_DEPTH, bindparam("dispatched_found_on")),
        else_=urls.c.found_on_url_id,
    ),
}
_FETCHED = _URL_ROW.values(
    fetch_state="fetched",
    status_code=bindparam("response_status"),
    content_type=bindparam("response_type"),
    content_encoding=bindparam("response_encoding"),
    size_bytes=bindparam("decoded_size"),
    transferred_bytes=bindparam("transferred_size"),
    response_time_ms=bindparam("response_ms"),
    fetched_at=bindparam("request_at"),
    attempt_count=bindparam("attempts"),
    redirect_location=bindparam("location"),
    in_redirect_loop=bindparam("loop_flag"),
    parsed=bindparam("is_parsed"),
    parse_error=bindparam("parse_failure"),
    parse_error_message=bindparam("parse_failure_message"),
    body_truncated=bindparam("truncated"),
    blocked_by_robots_txt=bindparam("robots_blocked"),
    **_WRITE_BACK,
)
# Only on what the skip was decided on: a URL lowered or raised since then stays queued.
_SKIPPED = _URL_ROW.where(
    _AT_THE_DISPATCHED_DEPTH, urls.c.discovered_via == bindparam("dispatched_via")
).values(
    fetch_state="skipped",
    skip_reason=bindparam("reason"),
    blocked_by_robots_txt=bindparam("robots_blocked"),
    attempt_count=0,
)
_ERRORED = _URL_ROW.values(
    fetch_state="error",
    fetch_error=bindparam("failure"),
    fetch_error_message=bindparam("failure_message"),
    fetched_at=bindparam("request_at"),
    attempt_count=bindparam("attempts"),
    blocked_by_robots_txt=bindparam("robots_blocked"),
    **_WRITE_BACK,
)
_UNWRITTEN = _URL_ROW.values(
    fetch_state="error",
    fetch_error="record_failed",
    fetch_error_message=bindparam("failure_message"),
    attempt_count=bindparam("attempts"),
    blocked_by_robots_txt=bindparam("robots_blocked"),
    **_WRITE_BACK,
)
# The first outcome sets its flag and contributes to the committed tally in the same unit.
_NEVER_PROCESSED = urls.c.ever_processed == false()
_FIRST_FETCHED = _FETCHED.where(_NEVER_PROCESSED).values(ever_processed=True)
_FIRST_ERRORED = _ERRORED.where(_NEVER_PROCESSED).values(ever_processed=True)
_FIRST_UNWRITTEN = _UNWRITTEN.where(_NEVER_PROCESSED).values(ever_processed=True)
_HISTORY_PRESENT = "SELECT 1 FROM pragma_table_info('urls') WHERE name = 'ever_processed'"
# What a URL queued again no longer has: the outcome of its failed request.
_OUTCOME_CLEARED = {
    "fetch_state": "queued",
    "fetch_error": null(),
    "fetch_error_message": null(),
    "fetched_at": null(),
    "blocked_by_robots_txt": null(),
    "attempt_count": 0,
}
# An error URL that an outage re-queues; its depth and provenance stay.
_REQUEUED = (
    update(urls)
    .where(
        urls.c.id.in_(bindparam("url_ids", expanding=True)),
        urls.c.fetch_state == literal_column("'error'"),
    )
    .values(**_OUTCOME_CLEARED)
)
# What a continue requests again, over the whole table: outcomes that are usually transient,
# which is what makes a failed Crawl resumable (020-add-crawl-core D1).
_CONTINUE_REQUEUED = (
    update(urls)
    .where(
        or_(
            urls.c.fetch_state == literal_column("'error'"),
            and_(
                urls.c.fetch_state == literal_column("'skipped'"),
                urls.c.skip_reason == literal_column("'robots_unreachable'"),
            ),
        )
    )
    .values(**_OUTCOME_CLEARED, skip_reason=null())
)
# A literal, as the partial index urls_crawl_depth_id is declared, so the frontier reads use it
# without the plan depending on a bound value (020-add-crawl-core D1).
_IS_QUEUED = urls.c.fetch_state == literal_column("'queued'")
_LISTED = urls.c.discovered_via == "xml_sitemap"
_FRONTIER = select(
    urls.c.id, urls.c.url, urls.c.crawl_depth, urls.c.discovered_via, urls.c.found_on_url_id
)
_QUEUED = (
    _FRONTIER.where(
        _IS_QUEUED,
        urls.c.crawl_depth == bindparam("depth"),
        urls.c.id > bindparam("after"),
    )
    .order_by(urls.c.id)
    .limit(bindparam("size"))
)
_SCHEDULED = _QUEUED.add_columns(redirect_waits.c.deadline).outerjoin(
    redirect_waits, redirect_waits.c.target_id == urls.c.id
)
_PENDING_FILES = (
    _FRONTIER.add_columns(redirect_waits.c.deadline)
    .outerjoin(redirect_waits, redirect_waits.c.target_id == urls.c.id)
    .where(
        _IS_QUEUED,
        urls.c.crawl_depth == bindparam("depth"),
        urls.c.id > bindparam("after"),
        urls.c.discovered_via.in_(("sitemap_input", "sitemap_index", "redirect")),
    )
    .order_by(urls.c.id)
)
_FIRST_WAIT = select(func.min(redirect_waits.c.deadline))
_DUE_IDS = (
    select(redirect_waits.c.target_id)
    .where(redirect_waits.c.deadline <= bindparam("now"))
    .order_by(redirect_waits.c.deadline, redirect_waits.c.target_id)
    .limit(bindparam("size"))
)
_RELEASE = (
    delete(redirect_waits)
    .where(redirect_waits.c.target_id.in_(_DUE_IDS))
    .returning(redirect_waits.c.target_id)
)
_DUE_URLS = _FRONTIER.where(_IS_QUEUED, urls.c.id.in_(bindparam("ids", expanding=True))).order_by(
    urls.c.id
)
_COUNTS = select(
    func.count().label("discovered"),
    func.count().filter(urls.c.fetch_state == "fetched").label("fetched"),
    func.count().filter(urls.c.fetch_state == "error").label("errors"),
    func.count().filter(urls.c.fetch_state == "skipped").label("skipped"),
    func.count().filter(_IS_QUEUED).label("queued"),
    func.count().filter(urls.c.parsed == 1).label("pages"),
    *(
        func.count()
        .filter(urls.c.status_code.between(low, low + 99))
        .label(f"status_{low // 100}xx")
        for low in (200, 300, 400, 500)
    ),
    func.count().filter(~urls.c.status_code.between(200, 599)).label("status_other"),
)
_COUNTS_WITH_HISTORY = _COUNTS.add_columns(
    func.count().filter(urls.c.ever_processed == true()).label("processed")
)
_NEXT_DEPTH = select(func.min(urls.c.crawl_depth)).where(
    _IS_QUEUED, urls.c.crawl_depth > bindparam("depth")
)


def record_seed(
    url: NormalizedUrl, *, is_internal: bool, in_scope: bool
) -> Callable[[Connection], int]:
    """A unit that records the Seed as queued, once, and returns its id."""
    seed = NewUrl(url=url, is_internal=is_internal, in_scope=in_scope, discovered_via="seed")
    return record_seeds((seed,))


def record_seeds(inputs: Sequence[NewUrl]) -> Callable[[Connection], int]:
    """Queue missing Seeds or input files in order on admission. Return the first ID."""
    if not inputs:
        raise RuntimeError("Admission requires a Seed or a sitemap file.")

    def unit(connection: Connection) -> int:
        for batch in batched(inputs, _READ_CHUNK):
            rows = [_new_row(seed, None) | {"crawl_depth": 0} for seed in batch]
            insert_urls(connection, _INSERT_URL, rows)
        url_id: int = connection.execute(_URL_ID, {"url": inputs[0].url}).scalar_one()
        return url_id

    return unit


def insert_urls(
    connection: Connection, statement: Insert, rows: Sequence[Mapping[str, Any]]
) -> CursorResult[Any]:
    """The one way rows go into urls: each binds its origin, whose row is recorded first, or
    the insert fails on a NULL origin_id."""
    record_origins(connection, origin_rows(rows))
    return connection.execute(statement, list(rows))


def queued_batch(
    depth: int, after: int, size: int, max_redirects: int, *, include_waits: bool = False
) -> Callable[[Connection], tuple[QueuedUrl, ...]]:
    """A unit that only reads: the next queued URLs at `depth` whose id is above `after`."""
    statement = _SCHEDULED if include_waits else _QUEUED

    def unit(connection: Connection) -> tuple[QueuedUrl, ...]:
        rows = connection.execute(statement, {"depth": depth, "after": after, "size": size})
        return tuple(_queued_urls(connection, rows, max_redirects, include_waits))

    return unit


_LISTED_KEYS = select(urls.c.url).where(_LISTED)
_LISTED_FILES = select(sitemap_overlaps.c.url_id).where(sitemap_overlaps.c.listed)
_BLOCKED = (
    select(urls.c.url).where(urls.c.skip_reason == "blocked_by_robots_txt").order_by(urls.c.id)
)
_SCOPE_ROWS = (
    select(urls.c.id, urls.c.url, urls.c.is_internal, urls.c.in_scope)
    .where(urls.c.id > bindparam("after"))
    .order_by(urls.c.id)
    .limit(bindparam("size"))
)
_LISTED_ROWS = _SCOPE_ROWS.where(_LISTED)


def seed_spellings(connection: Connection) -> tuple[str, ...]:
    return tuple(connection.scalars(select(seeds.c.url).order_by(seeds.c.position)))


def blocked_sitemap_seeds(connection: Connection) -> tuple[NormalizedUrl, ...]:
    """A file or Link can be skipped before a sitemap names it as a Seed."""
    listed = _LISTED
    if inspect(connection).has_table(sitemap_overlaps.name):
        listed = listed | urls.c.id.in_(_LISTED_FILES)
    keys: Iterable[str] = connection.scalars(_BLOCKED.where(listed))
    return tuple(NormalizedUrl(key) for key in keys)


def sitemap_seeds(connection: Connection) -> tuple[tuple[str, ...], dict[str, NormalizedUrl]]:
    """Seed position is independent of when a Link or redirect first found the URL."""
    spellings = seed_spellings(connection)
    listed: Iterable[str] = connection.scalars(_LISTED_KEYS)
    return spellings, {key: NormalizedUrl(key) for key in listed}


type Reclassify = Callable[[int, NormalizedUrl], Reclassified]


def reclassify_sitemap_urls(
    connection: Connection, decide: Reclassify, *, changed_hosts: bool
) -> None:
    """A recovered sitemap can change Scope for Links found in an earlier run.

    Otherwise only the listed Seeds have provisional flags. Read in bounded batches
    so a large frontier never has to fit in memory to update the affected URLs.
    """
    statement = _SCOPE_ROWS if changed_hosts else _LISTED_ROWS
    after = 0
    while rows := connection.execute(statement, {"after": after, "size": _READ_CHUNK}).all():
        changes = []
        for row in rows:
            final = decide(row.id, NormalizedUrl(row.url))
            if final.is_internal != row.is_internal or final.in_scope != row.in_scope:
                changes.append(final)
        if changes:
            reclassify_urls(changes)(connection)
        after = rows[-1].id


def pending_file(
    depth: int, after: int, max_redirects: int
) -> Callable[[Connection], QueuedUrl | None]:
    """Read one file. Its response can change the next file's depth or provenance."""

    def unit(connection: Connection) -> QueuedUrl | None:
        with connection.execute(_PENDING_FILES, {"depth": depth, "after": after}) as rows:
            for queued in _queued_urls(connection, rows, max_redirects, True):
                if queued.sitemap_file:
                    return queued
        return None

    return unit


def release_redirects(
    now: float, size: int, max_redirects: int
) -> Callable[[Connection], tuple[tuple[QueuedUrl, ...], float | None]]:
    """Re-read due targets by ID. A shorter path may have changed their depth or provenance."""

    def unit(connection: Connection) -> tuple[tuple[QueuedUrl, ...], float | None]:
        ids: Sequence[int] = (
            connection.execute(_RELEASE, {"now": now, "size": size}).scalars().all()
        )
        batch: tuple[QueuedUrl, ...] = ()
        if ids:
            rows = connection.execute(_DUE_URLS, {"ids": ids})
            batch = tuple(_queued_urls(connection, rows, max_redirects, False))
        return batch, connection.execute(_FIRST_WAIT).scalar()

    return unit


def _queued_urls(
    connection: Connection, rows: Iterable[Any], max_redirects: int, include_waits: bool
) -> Iterator[QueuedUrl]:
    for row in rows:
        yield QueuedUrl(
            id=row.id,
            url=NormalizedUrl(row.url),
            crawl_depth=row.crawl_depth,
            discovered_via=row.discovered_via,
            found_on_url_id=row.found_on_url_id,
            redirect_at=row.deadline if include_waits else None,
            chain_via=chain_via(connection, row.discovered_via, row.found_on_url_id, max_redirects),
        )


def seed_chain_urls(
    seed: NormalizedUrl, max_redirects: int
) -> Callable[[Connection], SeedChainUrls]:
    """A unit that only reads: the Seed's Redirect Chain as the file holds it, from the Seed
    along redirect_url_id, at most `max_redirects` + 1 hops; its last URL is the one it ends on,
    a target never requested included."""

    def unit(connection: Connection) -> SeedChainUrls:
        url_id, url, following = connection.execute(_SEED_HOP, {"url": seed}).one()
        chain = [(url_id, NormalizedUrl(url))]
        for _ in range(max_redirects + 1):
            if following is None or any(following == known for known, _ in chain):
                break
            url_id, url, following = connection.execute(_HOP, {"url_id": following}).one()
            chain.append((url_id, NormalizedUrl(url)))
        return tuple(chain)

    return unit


def requeue(url_ids: Sequence[int]) -> Callable[[Connection], UrlTally]:
    """A unit that puts error URLs back in the queue, so they are requested again."""

    def unit(connection: Connection) -> UrlTally:
        count = 0
        # In chunks, since one IN of every id would pass SQLite's limit on bound parameters.
        for start in range(0, len(url_ids), _READ_CHUNK):
            chunk = list(url_ids[start : start + _READ_CHUNK])
            count += connection.execute(_REQUEUED, {"url_ids": chunk}).rowcount
        return UrlTally(errors=-count, queued=count)

    return unit


def seed_answered(seed: NormalizedUrl) -> Callable[[Connection], bool]:
    """A unit that only reads: whether the Seed, or its origin's robots.txt, got an HTTP
    response in an earlier run of the Crawl."""

    def unit(connection: Connection) -> bool:
        answered: bool = connection.execute(
            select(
                exists().where(urls.c.url == seed, urls.c.status_code.is_not(None))
                | exists().where(
                    origins.c.origin == url_origin(seed), origins.c.robots_status_code.is_not(None)
                )
            )
        ).scalar_one()
        return answered

    return unit


def answered_input(connection: Connection) -> NormalizedUrl | None:
    """Choose a previously fetched input for probing when Resume skips completed Seeds."""
    url: str | None = connection.execute(
        select(urls.c.url)
        .where(
            urls.c.discovered_via.in_(("list", "xml_sitemap")),
            urls.c.status_code.is_not(None),
        )
        .order_by(urls.c.id)
        .limit(1)
    ).scalar_one_or_none()
    return NormalizedUrl(url) if url is not None else None


def requeue_for_a_continue(connection: Connection) -> None:
    """Inside the continue's unit, before its counts are read."""
    connection.execute(_CONTINUE_REQUEUED)


def next_depth(depth: int) -> Callable[[Connection], int | None]:
    """A unit that only reads: the shallowest depth deeper than `depth` with a queued URL."""

    def unit(connection: Connection) -> int | None:
        deeper: int | None = connection.execute(_NEXT_DEPTH, {"depth": depth}).scalar()
        return deeper

    return unit


_STATE_OF = select(urls.c.url, urls.c.fetch_state).where(
    urls.c.url.in_(bindparam("urls", expanding=True))
)
# The bound parameters of one IN read, well below SQLite's limit.
_READ_CHUNK = 500


def _tally_of(state: FetchState) -> UrlTally:
    return UrlTally(
        fetched=int(state == "fetched"),
        errors=int(state == "error"),
        skipped=int(state == "skipped"),
        queued=int(state == "queued"),
    )


_RECORDED_AS = {state: _tally_of(state) for state in ("fetched", "error", "skipped", "queued")}
_FROM_QUEUED = {
    state: _RECORDED_AS[state] - _RECORDED_AS["queued"] for state in ("fetched", "error", "skipped")
}


def _discovered_tally(
    before: dict[str, FetchState], after: Iterable[tuple[str, FetchState]]
) -> UrlTally:
    """`after` holds the rows the upsert inserted or changed: a URL not in `before` is new."""
    tally = UrlTally()
    for url, state in after:
        old = before.get(url)
        if old is None:
            tally += _RECORDED_AS[state] + UrlTally(discovered=1)
        elif old != state:
            tally += _RECORDED_AS[state] - _RECORDED_AS[old]
    return tally


def _states(connection: Connection, urls_: list[str]) -> dict[str, FetchState]:
    states: dict[str, FetchState] = {}
    for start in range(0, len(urls_), _READ_CHUNK):
        chunk = urls_[start : start + _READ_CHUNK]
        states.update((url, state) for url, state in connection.execute(_STATE_OF, {"urls": chunk}))
    return states


_RESPONSE_CLASSES = {
    2: UrlTally(status_2xx=1),
    3: UrlTally(status_3xx=1),
    4: UrlTally(status_4xx=1),
    5: UrlTally(status_5xx=1),
}
_OTHER_RESPONSE = UrlTally(status_other=1)


def _append_seeds(connection: Connection, listed: Sequence[Seed], max_redirects: int) -> UrlTally:
    """Keep the original spellings of URLs first listed as Seeds in this file."""
    position: int = connection.execute(_LAST_POSITION).scalar() or 0
    tally = UrlTally()
    for batch in batched(listed, _READ_CHUNK):
        given: dict[NormalizedUrl, str] = {}
        for seed in batch:
            given.setdefault(seed.url, seed.given)
        before = _states(connection, [seed.url for seed in batch])
        files = list_files(connection, before.keys(), max_redirects)
        rows = [
            _new_row(
                NewUrl(url=url, is_internal=True, in_scope=True, discovered_via="xml_sitemap"),
                None,
            )
            | {"crawl_depth": 0}
            for url in given
            if url not in files
        ]
        # RETURNING identifies frontier changes. Listing a file changes only the Seeds.
        admitted: dict[str, FetchState] = {}
        fetched = []
        if rows:
            for row in insert_urls(connection, _INSERT_LISTED, rows):
                admitted[row.url] = row.fetch_state
                if row.fetch_state == "fetched":
                    fetched.append(row.id)
        if admitted:
            promote_seed_pages(connection, fetched)
            if before:
                tally += _discovered_tally(before, admitted.items())
            else:
                tally += UrlTally(discovered=len(admitted), queued=len(admitted))
        fresh = [text for url, text in given.items() if url in admitted or files.get(url)]
        if fresh:
            connection.execute(
                _INSERT_SEED,
                [{"position": i, "url": text} for i, text in enumerate(fresh, position + 1)],
            )
            position += len(fresh)
    return tally


def record_fetched(
    fetched: FetchedUrl, *, sitemap_seeds: tuple[Seed, ...] = (), sitemap_max_redirects: int = 0
) -> UrlUnit:
    """A unit that records the URL's response, the URLs discovered from it and its rows."""
    url_id, redirect = fetched.url_id, fetched.redirect
    values = {
        "url_id": url_id,
        "response_status": fetched.status_code,
        "response_type": fetched.content_type,
        "response_encoding": fetched.content_encoding,
        "decoded_size": fetched.size_bytes,
        "transferred_size": fetched.transferred_bytes,
        "response_ms": fetched.response_time_ms,
        "attempts": fetched.attempt_count,
        "location": None if redirect is None else redirect.location,
        # 0 for any 3xx response until its redirect closes a loop.
        "loop_flag": None if redirect is None else False,
        "request_at": fetched.fetched_at,
        "is_parsed": fetched.parsed,
        "parse_failure": fetched.parse_error,
        "parse_failure_message": fetched.parse_error_message,
        "truncated": fetched.body_truncated,
        "robots_blocked": fetched.blocked_by_robots_txt,
        **_provenance_values(fetched.provenance),
    }
    new_rows = [_new_row(new, url_id) for new in fetched.discovered]
    target = None if redirect is None else redirect.target
    redirect_row = None if target is None else _new_row(target, url_id)
    max_redirects = 0 if redirect is None else redirect.max_redirects
    response = _RESPONSE_CLASSES.get(fetched.status_code // 100, _OTHER_RESPONSE)
    fetched_tally = _FROM_QUEUED["fetched"] + response

    def unit(connection: Connection) -> Recording:
        tally = fetched_tally + _record_outcome(
            connection, values, first=_FIRST_FETCHED, later=_FETCHED
        )
        if sitemap_seeds:
            tally += _append_seeds(connection, sitemap_seeds, sitemap_max_redirects)
        if not new_rows and redirect_row is None:
            write_rows(connection, fetched.rows)
            return Recording(recorded=True, tally=tally)
        # The stored depth, which a Checked URL answering late may have lowered while the URL
        # was in flight, so what it links to stays one deeper than it.
        depth: int = connection.execute(_DEPTH, {"url_id": url_id}).scalar_one()
        # The unique index urls_url is the only dedup: no URL map in memory (020-add-crawl-core D1).
        unavailable: tuple[NormalizedUrl, ...] = ()
        if new_rows:
            change, unavailable = _discovered(
                connection,
                [{**row, "crawl_depth": depth + 1} for row in new_rows],
                sitemap_max_redirects=sitemap_max_redirects,
            )
            tally += change
        failure: RedirectFailure | None = None
        if redirect_row is not None:
            # A redirect is no Link: its target keeps the depth.
            row = {**redirect_row, "crawl_depth": depth}
            statement = _INSERT_DISCOVERED_RETURNING
            hops, via = redirect_chain(connection, url_id, max_redirects)
            if hops >= max_redirects:
                failure = "max_redirects"
                row |= {"fetch_state": "skipped", "skip_reason": "max_redirects"}
            elif via in ("sitemap_input", "sitemap_index"):
                remember_index(connection, row["url"], depth)
            elif via in RESOURCE_LINK_TYPES:
                statement = _INSERT_RESOURCE_REDIRECT_RETURNING
            change, _ = _discovered(connection, [row], statement=statement)
            tally += change
            target_id: int = connection.execute(_URL_ID, {"url": row["url"]}).scalar_one()
            # A Resource can change the provenance of an already queued target.
            if change.queued and redirect is not None and redirect.redirect_at is not None:
                set_redirect_wait(connection, target_id, redirect.redirect_at)
            if link_redirect(connection, url_id, target_id):
                failure = "redirect_loop"
        write_rows(connection, fetched.rows)
        return Recording(
            recorded=True, tally=tally, redirect_failure=failure, unavailable_sitemaps=unavailable
        )

    return unit


def _discovered(
    connection: Connection,
    rows: list[dict[str, Any]],
    *,
    statement: Insert = _INSERT_DISCOVERED_RETURNING,
    sitemap_max_redirects: int = 0,
) -> tuple[UrlTally, tuple[NormalizedUrl, ...]]:
    """Return count changes and any child files whose bodies are unavailable."""
    # What the rows were before: the upsert returns what it wrote, never what it found.
    before = _states(connection, [row["url"] for row in rows])
    unavailable: list[NormalizedUrl] = []
    if before and rows[0]["discovered_via"] == "sitemap_index":
        statement = _INSERT_CHILD_RETURNING
        for batch in batched((r for r in rows if r["url"] in before), _READ_CHUNK):
            missed = admit_children(connection, batch, sitemap_max_redirects)
            unavailable.extend(NormalizedUrl(key) for key in missed)
    written = [(row.url, row.fetch_state) for row in insert_urls(connection, statement, rows)]
    return _discovered_tally(before, written), tuple(unavailable)


def _new_row(new: NewUrl, found_on: int | None) -> dict[str, Any]:
    return {
        "url": new.url,
        "host": url_host(new.url),
        "origin": url_origin(new.url),
        "is_internal": new.is_internal,
        "in_scope": new.in_scope,
        "discovered_via": new.discovered_via,
        "found_on_url_id": found_on,
        "fetch_state": "queued" if new.skip_reason is None else "skipped",
        "skip_reason": new.skip_reason,
        "parsed": False,
    }


def reclassify_urls(decisions: Sequence[Reclassified]) -> Callable[[Connection], None]:
    """Settle URL and origin flags together.

    An origin's URLs share its host decision. Their in_scope flags may differ.
    """
    rows = [
        {"url_id": d.url_id, "internal": d.is_internal, "scoped": d.in_scope} for d in decisions
    ]

    def unit(connection: Connection) -> None:
        connection.execute(_RECLASSIFIED, rows)
        connection.execute(_RECLASSIFIED_ORIGIN, rows)

    return unit


def record_skipped(skipped: SkippedUrl) -> UrlUnit:
    """A unit that records a URL as not requested, why, and its rows, unless a shorter path
    lowered its depth after the skip was decided: it then stays queued (020-add-crawl-core D5)."""
    values = {
        "url_id": skipped.url_id,
        "reason": skipped.skip_reason,
        "robots_blocked": skipped.blocked_by_robots_txt,
        **_provenance_values(skipped.provenance),
    }

    def unit(connection: Connection) -> Recording:
        if not connection.execute(_SKIPPED, values).rowcount:
            return Recording(recorded=False, tally=UrlTally())
        write_rows(connection, skipped.rows)
        return Recording(recorded=True, tally=_FROM_QUEUED["skipped"])

    return unit


def record_error(errored: ErroredUrl) -> UrlUnit:
    """A unit that records a URL whose request got no HTTP response, why, and its rows."""
    values = {
        "url_id": errored.url_id,
        "failure": errored.fetch_error,
        "failure_message": errored.fetch_error_message,
        "request_at": errored.fetched_at,
        "attempts": errored.attempt_count,
        "robots_blocked": errored.blocked_by_robots_txt,
        **_provenance_values(errored.provenance),
    }

    def unit(connection: Connection) -> Recording:
        tally = _FROM_QUEUED["error"] + _record_outcome(
            connection, values, first=_FIRST_ERRORED, later=_ERRORED
        )
        write_rows(connection, errored.rows)
        return Recording(recorded=True, tally=tally)

    return unit


def record_unwritten(
    url_id: int,
    message: str,
    *,
    blocked_by_robots_txt: bool | None,
    attempt_count: int,
    provenance: Provenance,
) -> UrlUnit:
    """The fallback unit of a URL whose own unit failed: only its state, what robots.txt said
    of it, and the requests made for it."""
    values = {
        "url_id": url_id,
        "failure_message": message,
        "robots_blocked": blocked_by_robots_txt,
        "attempts": attempt_count,
        **_provenance_values(provenance),
    }

    def unit(connection: Connection) -> Recording:
        tally = _FROM_QUEUED["error"] + _record_outcome(
            connection, values, first=_FIRST_UNWRITTEN, later=_UNWRITTEN
        )
        return Recording(recorded=True, tally=tally)

    return unit


def _has_processed_history(connection: Connection) -> bool:
    # Files created before the flag was declared retain their schema and no exact history.
    key = "urls.ever_processed"
    if key not in connection.info:
        connection.info[key] = connection.exec_driver_sql(_HISTORY_PRESENT).scalar() is not None
    return bool(connection.info[key])


def _record_outcome(
    connection: Connection, values: dict[str, Any], *, first: Update, later: Update
) -> UrlTally:
    if _has_processed_history(connection) and connection.execute(first, values).rowcount == 1:
        return _NEWLY_PROCESSED
    connection.execute(later, values)
    return _ALREADY_PROCESSED


_NEWLY_PROCESSED = UrlTally(processed=1)
_ALREADY_PROCESSED = UrlTally()


def _provenance_values(provenance: Provenance) -> dict[str, object]:
    return {
        "dispatched_depth": provenance.crawl_depth,
        "dispatched_via": provenance.discovered_via,
        "dispatched_found_on": provenance.found_on_url_id,
    }


def url_counts() -> Callable[[Connection], UrlCounts]:
    """A unit that only reads: the counts of a Crawl's result, from the rows."""

    def unit(connection: Connection) -> UrlCounts:
        counts = _COUNTS_WITH_HISTORY if _has_processed_history(connection) else _COUNTS
        return UrlCounts(**connection.execute(counts).one()._mapping)

    return unit
