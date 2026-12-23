> **Draft** — re-grounded against the code with `/opsx:update` before this change starts; `Green:` names are hints, not requirements.

Each task below is one vertical TDD slice and one commit. It is done when:
1. the test for the named scenario, written first at the named seam, fails for the right reason
2. only enough code is written to make it pass
3. the [quick checks](../../../CONTRIBUTING.md#checks) and the affected tests pass
4. the commit message names the scenario

Seams (docs/testing.md):
- **[3+6]**: crawl the fixture site through the Crawl Service, with test extractors added to `020`'s `default_hooks()`, then read the documented tables read-only
- **[CLI]**: seam 1, `CliRunner`
- **[Subprocess]**: seam 1, a real `linx` process

Group 1 is the benchmark, run against `020`'s in-process executor. Groups 2–4 build the pool, which is unconditional in v0.1 (the user's decision of 2026-10-11).

## 1. The 10k HTTP release baseline

- [ ] 1.1 Benchmark: add `scripts/crawl_500k.py` with its synthetic 500,000-page fixture site, which injects a share of the hostile fixtures' faults, deeply nested `<div>` Pages over the deadline and Pages that end their worker included; the site is seeded, records its injected counts, has a latency option and a direct mode (design D6). It records URLs per second, peak memory, machine-wide CPU and clock frequency, the crawl file's size with each table's share, the WAL peak, and the share of the crawl process's CPU time spent in page preparation, and it fails a run that crashes, grows its memory, or leaves a URL unaccounted for in `urls`. Check it on a 10,000-page run locally.
  The release HTTP run accounted for all 12,175 URLs, with 9,990 parsed
  Pages and ten injected HTTP 500 outcomes. The accepted run uses Links layout A.

- [x] 1.2 Docs: run the 10,000-Page HTTP baseline against `020`'s in-process executor, and record its results, the machine and the commit in `docs/benchmarks.md`.
- [ ] 1.3 Check: the crawl-file layout variants (design D6). For the `links` layout, if `030`'s task 10.1 has already chosen it, record that choice; otherwise run 10.1's four layouts and decision rule, and record the choice in the "Links layout" section of `docs/benchmarks.md`, which 10.1 then takes. Also measure a 16 KB page size, a zstd dictionary for stored HTML, and the WAL size of a ~100k-Page run without a concurrent reader, and record them.
  The four-layout experiment selected layout C (`WITHOUT ROWID` with
  `(target_url_id, type)`), at 60.10 attempted Pages/s in the pooled Writer
  trials. See [Links layout](../../../docs/benchmarks.md#links-layout).
  The 16 KiB, zstd dictionary and 100k no-reader WAL results are recorded in
  [SQLite and HTML storage experiments](../../../docs/benchmarks.md#sqlite-and-html-storage-experiments).
  The integrated check remains pending.

- [ ] 1.4 Review: run the code-review skill on group 1's commits, then refactor with the whole suite green.

## 2. Page preparation in worker processes

- [ ] 2.1 [3+6] Drive "Pages are parsed outside the crawl process".

  Done when: the pool executor in `openlinx.crawl.parse_pool` implements `020`'s `PageExecutor.prepare(url, response)` with its own `spawn` workers, one Page per worker at a time; each worker starts with the settings snapshot and the registered extractors, and a work item carries only the response (design D1); extractors and handlers are unchanged.
- [ ] 2.2 [CLI] Drive "The number of parse workers is reported": `parse_workers` in `crawl_started`, from the physical core count of design D1. Done when: `psutil` is a runtime dependency, imported in `openlinx.crawl.parse_pool` only, and `tests/cli/test_startup.py` still passes.
- [ ] 2.3 [Subprocess, Windows in CI] Drive "Pages are parsed in worker processes on Windows (Windows)".
- [x] 2.4 Docs: document the parse pool (start method, worker count, the snapshot sent once when a worker starts, the unchanged extractor interface) in `docs/architecture.md`.
- [ ] 2.5 Review: run the code-review skill on group 2's commits, then refactor with the whole suite green.

## 3. Bounded queue and crash containment

- [ ] 3.1 [3+6] Drive "Fetching waits for slow parsing": the permit semaphore of `020`'s global request cap + 2 × `parse_workers` (design D2); on the single-host fixture site, `--concurrency` bounds the requests first.
- [ ] 3.2 [3+6] Drive "A crashed worker is recorded": a dead worker's one Page is `worker_crashed`, and the worker is replaced (design D3).
- [ ] 3.3 [3+6] Drive "The Crawl continues after a worker crash".
- [ ] 3.4 [3+6] Drive "A Page that takes too long to prepare is recorded": `PREPARE_DEADLINE_SECONDS`, from the moment a worker takes the Page; the worker over it is killed and replaced, and the URL gets `parse_timeout` (design D8).
- [ ] 3.5 [3+6] Drive "The Crawl continues after a preparation timeout".
- [ ] 3.6 [3+6] Drive "Other Pages are not charged for a preparation timeout".
- [x] 3.7 Docs: document the queue bound, crash handling and the preparation deadline (its value, and why it is a constant) in `docs/architecture.md`.
- [ ] 3.8 Review: run the code-review skill on group 3's commits, then refactor with the whole suite green.

## 4. Shutdown and Windows consoles

- [ ] 4.1 [Subprocess] Drive "No parse worker outlives a completed Crawl": the owner closes each worker's work socket and joins it (design D4).
- [ ] 4.2 [Subprocess] Drive "An interrupt ends the parse workers": the owner handles the interrupt, and a worker still preparing a Page when the grace period of `020`'s `StopSignal` ends is killed, its URL left `queued`.
- [ ] 4.2a [Subprocess, Windows in CI] Drive "Ctrl+Break ends the parse tree during Windows bootstrap" with targeted and broadcast events for the guardian, an initial worker and a replacement. Check console isolation, redirected streams, native exit status and Store recovery. Include no-signal and negative controls for inherited consoles and missing early shutdown.
- [ ] 4.2b [Windows foreground console] Exercise keyboard Ctrl+C and Ctrl+Break during bootstrap and during Page preparation. Check the same interrupt stop, exit bound, window visibility and Store outcome on the exact candidate.
- [ ] 4.2c [Subprocess, Windows in CI] Hold a child in bootstrap and send a second Ctrl+Break after the first reaches `stopping`. Verify the owner's exit 130, no surviving parse child within 10 seconds, the last committed Store rows, and a fresh two-Page recovery Crawl.
- [ ] 4.3 [Subprocess, Windows in CI] Drive "Parse workers open no console window (Windows)".
- [ ] 4.4 Docs: document shutdown and Windows console behaviour, including `CREATE_NO_WINDOW` and Job ownership from process creation, in `docs/architecture.md`.
- [ ] 4.5 Review: run the code-review skill on group 4's commits, then refactor with the whole suite green.

## 5. Change check

- [ ] 5.1 Rerun the 10,000-Page HTTP fixture with the pool, and with each variant of design D6 (the writer's url → id cache, the link extractor's fast paths), and record the results next to the baseline in `docs/benchmarks.md`.
  The default four-worker Crawl on layout A matched the in-process run
  across 3,976,427 Link rows and passed the Crawl-process RSS growth limit
  (56,274,944 of 67,108,864 bytes).
  [HTTP results](../../../docs/benchmarks.md#http-crawl-with-10000-seeded-page-urls)
  record the conditions for both runs. No [D6 series](../../../docs/benchmarks.md#excluded-d6-trials-2026-12-12)
  completed all six trials. Keep the cache and extractor comparisons open
  until a single uninterrupted series passes the same checks.

- [x] 5.2 Verify that every `#### Scenario:` in `specs/crawl-performance/spec.md` has exactly one test named after it.
- [ ] 5.3 Verify that the whole suite passes in CI on Windows, macOS and Linux × Python 3.12–3.14 with the coverage gate.
- [ ] 5.4 Review: run the code-review skill on the whole change against `specs/crawl-performance/spec.md`, then refactor with the whole suite green.

## After v0.1 publication

- [ ] Repeat the in-process baseline and pool runs at ~500,000 URLs on the full pipeline. Verify all outcomes, record RSS, WAL, table sizes and concurrent Issues latency, and sweep worker counts as specified in D6. Record the machine and exact revision in `docs/benchmarks.md`.
