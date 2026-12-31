"""Resolve the Seed's Redirect Chain before fixing the Crawl's final Scope."""

from openlinx.crawl.engine.context import CrawlContext
from openlinx.crawl.engine.crawl_warnings import seed_redirected_out_of_scope
from openlinx.crawl.pages.preparation import PageSettings
from openlinx.crawl.scope import ScopeDecision, ScopeRules
from openlinx.crawl.urls import NormalizedUrl
from openlinx.store.crawls import settle_seed_chain
from openlinx.store.records import QueuedUrl, Reclassified
from openlinx.store.urls import SeedChainUrls, seed_chain_urls


class SeedChain:
    """Only Follow links mode has one chain that can widen Scope. Its URLs are decided
    until its last response with a provisional Scope, which also
    admits the hosts of the Seed's registrable domain: a www Seed's apex target would else be
    External and checked, never followed. No other URL is decided with it, since a chain is
    3xx responses and no Link exists before it ends."""

    def __init__(self, scope: ScopeRules, seed: NormalizedUrl | None) -> None:
        self.scope = scope
        self._seed = seed
        self._provisional = scope.admitting_the_domain_of(seed) if seed is not None else scope

    @property
    def is_open(self) -> bool:
        return self._seed is not None

    def holds(self, queued: QueuedUrl) -> bool:
        """Whether `queued` is a URL of the open chain: a chain is 3xx responses at depth 0."""
        return self.is_open and queued.crawl_depth == 0

    def decide(self, url: NormalizedUrl, *, in_chain: bool) -> ScopeDecision:
        rules = self._provisional if self.is_open and in_chain else self.scope
        return rules.decide(url)

    def end(self) -> NormalizedUrl:
        """Closes the chain, once: a second end is a bug."""
        seed = self._seed
        if seed is None:
            raise RuntimeError("The Seed's Redirect Chain is already closed.")
        self._seed = None
        return seed

    def settle(
        self, chain: SeedChainUrls, *, responded: bool
    ) -> tuple[ScopeRules | None, list[Reclassified]]:
        """The Scope the ended chain widens to, when it ended with a response on another host
        of the Seed's registrable domain, and each URL of the chain decided again against the
        Scope it ended in."""
        final_url = chain[-1][1]
        widened = self.scope.widened_to(final_url) if responded else None
        if widened is not None:
            self.scope = widened
        decided = [(url_id, self.scope.decide(url)) for url_id, url in chain]
        return widened, [
            Reclassified(url_id=url_id, is_internal=d.is_internal, in_scope=d.in_scope)
            for url_id, d in decided
        ]


async def end_seed_chain(context: CrawlContext, chain: SeedChain, *, responded: bool) -> None:
    """Ends the Seed's Redirect Chain on the URL it ended on: its URLs are decided again
    against the Scope it ended in, which the Crawl records when it widened, and page
    preparation starts with that Scope. It is the one entry of three
    triggers: the chain's last response, before its own Page is prepared; a URL of the chain
    decided without a response; and, after depth 0, a chain that no URL decided."""
    # Before any await, so no second trigger can pass while this one reads the store.
    seed = chain.end()
    urls = await context.writer.run_async(seed_chain_urls(seed, context.settings.max_redirects))
    final_url = urls[-1][1]
    if chain.scope.is_out_of_scope(final_url):
        context.warnings.warn(seed_redirected_out_of_scope(seed, final_url))
    widened, decisions = chain.settle(urls, responded=responded)
    await context.writer.run_async(
        settle_seed_chain(
            decisions, None if widened is None else widened.to_json(), can_resume=not responded
        )
    )
    await start_pages(context, chain.scope)


async def start_pages(context: CrawlContext, scope: ScopeRules) -> None:
    """Start Page preparation once, as soon as the Scope can no longer change."""
    await context.pages.start(
        PageSettings(
            scope=scope,
            extractors=context.hooks.extractors,
            robots_token=context.settings.robots_user_agent,
            follow_nofollow=context.settings.follow_nofollow,
            strip_params=context.strip_params,
        )
    )
