## 1. Find the target and its source Pages

For every scenario below, use [the testing loop](../../../docs/testing.md)
one scenario at a time. Observe red at the named seam, make the smallest
change that gives green, and prove any initially green guard by a failing
mutation. Use literal results, real temporary Stores and the loopback site.
Only double documented system boundaries. Follow the [commit and check
schedule](../../../CONTRIBUTING.md#checks) for small related outcomes and
focused local checks. CI runs the full suite on pull requests. Review each
group's commits and refactor only with green checks.

- [x] 1.1 Drive "One response explains eight placements" at seam 2 with a real Store. Start the service and read-only target query. Verify the complete single row, the ordered header array, two distinct Pages, two canonical matches and exclusion of the 200 control.
- [x] 1.2 Drive "Five roles survive repeated placements" at seam 2. Add the source view and compare all five pairs in order, including the nofollow Link. Check the same relation supplies the summary.
- [x] 1.3 Drive "A 503 needs investigation even without Retry-After" and "An image needs one recheck" at seam 2. Check both header cases and the two-Page image result.
- [x] 1.4 Drive "Canonical Issue belongs to the source" and "Recorded canonical evidence takes precedence" at seam 2. Check the literal reason and the mismatched detail control.
- [x] 1.5 Drive "One Page has two roles" at seam 2 and "Repeated image Links share a target" at seams 3 and 2. Verify role deduplication and attribution with srcset and poster.
- [x] 1.6 Drive "Conflicting declarations do not identify a preferred URL" and "Only direct source Pages count" at seams 3 and 2. Verify empty source lists and the Checked URL beyond the selected folder.
- [x] 1.7 Drive "Parameter removal changes source roles with an identical summary" at seams 3 and 2. Check both ordered role lists on the same site and the 200 variants without parameter removal.
- [x] 1.8 Document the two views and their limits in `docs/querying.md`. Match the example to the service rows for the shared target and its sources.
- [x] 1.9 Review the group's commits for Standards and Spec. Check bounded reads, the shared source relation, and one snapshot under WAL and rollback journaling. Inspect the query plan for a popular target. Recheck affected cases after any fix.

## 2. Distinguish the saved response from the current run

- [x] 2.1 Drive "Only the last attempt supplies headers" and "A retry succeeds" at seams 3 and 2. Compare the last fields with the two observed responses and check exclusion after recovery.
- [x] 2.2 Drive "Only the robots request returns 429" and "A redirect carries a wait without a listed failure" at seams 3, 6 and 2. Verify the saved origin, skipped URLs and redirect header alongside the empty lists.
- [x] 2.3 Drive "Missing headers in a readable older Crawl" and "Missing image Rule in an older catalogue" at seam 2. Verify unavailable evidence is null while the remaining measured fields are returned.
- [x] 2.4 Drive "The target population is independent of Rules" and "A running Crawl has stale Issue rows" at seam 2. Check disabled Rules and each unfinished state in both views. Confirm the standard live Issues reader still works.
- [x] 2.5 Drive "Resume adds roles without a new target request" and "A 503 is older than its new canonical source" at seams 3, 6 and 2. Compare request counts, original request time, latest run times and the independent 200 control. Use SystemClock and stored timestamps without assuming strict clock order.
- [x] 2.6 Drive "No run history in a readable file" and "A run has only a recorded start" at seam 2. Verify the exact optional projections against both older layouts.
- [x] 2.7 Document time boundaries and the saved Rule lookup in `docs/querying.md`. Verify the lookup on the disabled and enabled controls and compare the Resume example with the stored rows.
- [x] 2.8 Review the group's commits for Standards and Spec. Check missing evidence, the final pass after Resume and unchanged request scheduling. Recheck affected cases after any fix.

## 3. Expose both forms through the CLI

- [ ] 3.1 Drive "Discover both views" at seam 1. Register the lazy adapter, list options, field sets and examples. Update the independent discovery fixture. Verify both help paths, `linx commands` and the startup allowlist.
- [ ] 3.2 Drive "Stopped without a recorded failure" and "The target argument is an exact key" at seam 1. Check explicit file selection, the count-only view, empty JSON and exit status.
- [ ] 3.3 Drive "Change projection between target batches" and "A recheck cursor cannot switch files" at seam 1. Check the ordered JSON Lines and the error on a copy with the same Crawl ID.
- [ ] 3.4 Drive "A cursor cannot change targets" and "A cursor splits two roles of one Page" at seam 1. Verify omitted and changed TARGET, empty stdout on error and all 102 distinct pairs across the split.
- [ ] 3.5 Drive "Header values cannot control the terminal" and "Missing required Rule storage" at seam 1. Verify escaped table bytes, exclusion of other headers and the standard invalid-file diagnostic.
- [ ] 3.6 Drive "No writes or requests" at seams 1, 3 and 6. Compare the loopback counters and read-only SQL dumps surrounding both calls.
- [ ] 3.7 Drive "Windows path and console" at seam 1 using a native subprocess. Check the path with spaces, UTF-8 output and LF. Leave native evidence pending until Windows runs it.
- [ ] 3.8 Drive "The installed Skill explains the offline Command" at seams 1 and 8. Install in a temporary project and verify both generated references. Leave the released copy in `skills/openlinx/` unchanged.
- [ ] 3.9 Document the Command in `docs/cli.md` and update the test map in `docs/testing.md`. Execute both examples on the fixture at seam 1 and compare with discovery.
- [ ] 3.10 Review the group's commits for Standards and Spec. Check existing query Commands, paging, platform results and generated references. Recheck affected cases after any fix.

## 4. Give conditional advice and verify the retest

- [ ] 4.1 Drive "Four conditional instructions" at seams 1 and 6. Update only the four catalogue messages. Check each condition precedes the general remedy and the saved guidance agrees with the catalogue.
- [ ] 4.2 Drive "Recorded instructions are preserved" at seams 1, 3 and 6. Check a stopped Crawl's saved text before and after the reads and Resume.
- [ ] 4.3 Drive "Two targets recover and a third stays unavailable" at seams 1 and 3. Compare the two ordered lists using explicit Crawl selection.
- [ ] 4.4 Drive "Recovery removes four specific matches" and "An image URL returns HTML" at seams 3 and 6. Verify unchanged sources, the four exact pairs and the image Link with its observed media type.
- [ ] 4.5 Drive "Independent outcomes survive recovery" at seams 3 and 6. Check the independent matches and run the existing reproducing SQL and Health Score guards.
- [ ] 4.6 Document the retest in `docs/rules.md`. Check the example against both Crawls and explain the External URL, stopped Crawl and HTML image limits.
- [ ] 4.7 Review the group's commits for Standards and Spec. Run `scripts/scenario_coverage.py` for both delta specs per `docs/testing.md`, require one collected test per scenario and distinguish collection from native results. Run strict OpenSpec validation and recheck affected cases after any fix.
