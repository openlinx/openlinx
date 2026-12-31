Drive one scenario at a time through the [Crawl Service timing seam](../../../docs/testing.md)
using the real Store. Follow [the focused check schedule](../../../CONTRIBUTING.md#checks).
Start each slice with the observed failure. If a safeguard passes at once,
prove it with a failing mutation and record the mutation in the commit.
Related slices for one outcome may share a green commit.

## 1. Redirect targets in the frontier

- [x] 1.1 Drive “A new target on another host waits for the redirect” with 302 first, then the other four statuses. Confirm the request times and both stored attempts. Carry the deadline from the Requester through the writer to dispatch.
- [x] 1.2 Drive “The target waits until the date with the same cap as the responding host”. Assert the four virtual start times. Reuse the host's header parsing and the end of the response.
- [x] 1.3 Drive “An independently queued target keeps its turn”. Check one request and the recorded relationship. Verify the decision uses the queue transition for the target even when a Resource changes provenance.
- [x] 1.4 Drive “A later target on the same destination host can start first”. Check both times and rerun the source-host pause cases in `tests/crawl/test_retry_timing.py`.
- [x] 1.5 Drive “A Checked URL can wait while the next Crawl Depth proceeds”. Check both starts and depths. Run the existing Seed Redirect Chain and Resource cases.
- [x] 1.6 Drive “Stop leaves the target available to Resume”. Check the stop time and queue, then continue from the same file and check the recorded attempts.
- [x] 1.7 Drive “The URL limit leaves a redirect target queued”. Verify the time and both URL rows. Run the existing URL limit, retry and network pause cases affected by scheduling.
- [x] 1.8 Document redirect timing, independent discovery and the lifetime of waits in `docs/crawling.md`. Check the example against the timing tests.
- [ ] 1.9 Review the group's commits for Standards and Spec. Inspect frontier reads with no delays and with delayed targets spanning more than one batch. Check writer replay, bounded memory and progress. Refactor with affected checks green.

## 2. Redirects while retrieving robots.txt

- [ ] 2.1 Drive “A robots.txt redirect to another host waits” at the same seam. Check the target's start, the original origin's verdict and absence of a request for the Seed. Run the related Stop, robots.txt identity and same-host timing cases.
- [ ] 2.2 Update the crawler's [request policy](../../../docs/crawler.md) and check it against both redirect paths. Run `uv run pytest tests/test_docs_links.py --no-cov`.
- [ ] 2.3 Review the group's commits for Standards and Spec. Verify the single timing policy, original robots.txt context, per-hop identity, no extra URL attempts and unchanged public schema. Refactor with affected checks green. Use GitHub Actions for the full suite before merge.
