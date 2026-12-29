## 1. Check whole documents and retain individual observations

Follow the [testing loop](../../../docs/testing.md) for each quoted
[scenario](specs/rules/spec.md). Start with one failing test at the named
seam, then make the smallest change that passes. For an initially green
guard, demonstrate a failing mutation, restore green and name the mutation
in the commit. Use literal results, the loopback site and temporary Stores.
Double only documented boundaries. Keep the original SQL available for
comparison as each query changes. Include the relevant documentation in
each small outcome. Follow the [focused checks](../../../CONTRIBUTING.md#checks)
for affected behaviour and consumers. CI runs the full suite on pull requests.

- [x] 1.1 Drive "Only the sparse document fails six checks" at seams 3+6. Crawl the four HTML responses and restrict the six queries at their inputs. Check the entire Affected URL set for each Rule and the explanatory comments in its saved SQL.
- [x] 1.2 Drive "Reset Content and an empty document differ" and "Neighbouring success codes can carry documents" at seam 2. Verify the empty 200 and both neighbouring codes still match. Check "Byte range remains observable" and "Apparent full range is still a 206" at seams 3+6, including the three header variants.
- [x] 1.3 Drive "A fragment cannot trigger length or multiplicity advice" at seam 2. Check both sets of measured values against all nine Rules. Rerun threshold and extractor-failure cases.
- [x] 1.4 Drive "A fragment cannot create a duplicate" and "A fragment cannot join a duplicate group" at seam 2. Qualify grouping and member selection. Verify the four empty results, then both 200 members and both literal counts per Rule with a matching 206.
- [x] 1.5 Drive "A partial source retains the declaration without advice" at seams 3+6 and 1. Check the stored canonical and three excluded Issues, then the target count and source detail in `linx http-rechecks`. Drive "A partial source can contain conflicting declarations" at seams 3+6 and verify both measured counts.
- [x] 1.6 Guard "Independent URL evidence survives", "Explicit directives on a partial response" and "The header survives a change to PDF" at seams 3+6. Verify all HTTP URLs, both directive sources and the retained header in two fresh Crawls of the same URL.
- [x] 1.7 Document the five populations in `docs/rules.md`. Check the four-Page and PDF examples against the seam 3+6 results and the affected `linx rules show` descriptions and SQL at seam 1. Update the test map in `docs/testing.md` for new modules.
- [x] 1.8 Review this group's commits for Standards and Spec. Check all 23 source queries, duplicate joins, preserved measurements and HTTP recheck consumers at the affected seams. Refactor with green checks.

## 2. Count redirects and reproduce the recorded Issues

- [x] 2.1 Drive "Not Modified is absent from redirect warnings" and "A redirect can lack a target" at seam 2. Exclude 304 from `internal-3xx` and check the 301 detail. Guard "Not Modified still counts as a response" at seam 1 with `linx summary`.
- [x] 2.2 Drive "One redirect before a cache response" and "Two redirects before a cache response" at seams 3+6. Change the recursive query input. Check the exact starting URLs, hop count and terminal URL. Rerun the loop and shared-suffix cases.
- [x] 2.3 Drive "Qualified Health Score" and "Qualified query reproduction" at seams 3+6. Verify the three stored numbers and compare every enabled query on the trusted fixture with the complete materialised rows, decoding JSON. Check "Qualified live Issues" at seams 2 and 1 on a running snapshot of those four responses, including the per-URL result and live score.
- [ ] 2.4 Guard "Previous final pass stays readable" at seams 1 and 6. Keep sanitised RC1 producer fixtures and reproduction instructions for the completed Crawl and its stopped counterpart with `--max-urls 3` and `--concurrency 1`. Run the Command with the spaced path, including native Windows in CI. Compare bytes before and after the read. Verify "Installed catalogue beside an older Crawl" at seams 1 and 6 with both trusted queries.
- [x] 2.5 Drive "Previous live queries survive continue" at seams 2, 3 and 1. Select the installed predicates on the read snapshot. Hold the pending response at the fixture boundary during Resume and check live totals, the Page's Issues and Health before releasing it. Guard "Untrusted text cannot alter a live result" at seam 2 on a disposable copy.
- [x] 2.6 Drive "Previous final query survives continue" and "All previous queries reproduce after continue" at seams 2 and 3+6. Bind the recognised catalogue to the final pass under the claim. Use normal recorded hooks, raise the limit and verify the saved Rule rows, score and all enabled results against RC1.
- [x] 2.7 Document the 304 exception, chain endpoint, installed catalogue and recorded SQL in `docs/rules.md` and `docs/querying.md`. Check both sets of examples at seam 1, including the description returned for `internal-3xx`. Explain when a fresh Crawl is needed.
- [x] 2.8 Review this group's commits for Standards and Spec. Check live and stored readers, disabled Rules, thresholds, read-only reproduction and the original chain and Health tests. Refactor with green checks.

## 3. Keep canonical targets and continued Pages consistent

- [x] 3.1 Guard "Reset Content retains evidence without creating a Page" at seams 3+6. Verify both raw headers, the HTML-only directive match and the exact source with its target reason.
- [x] 3.2 Drive "Canonical targets without a document" at seams 3+6. Coordinate the [Page data dependency](../030-add-page-data/specs/page-data/spec.md) with its owner before changing Page behaviour. Verify both Page decisions at seam 4 and its schema guidance at seams 1 and 6 through that change. Align the URL fallback here. Check all five targets were requested and none produces an Issue. Keep the 301 and failed-request controls.
- [x] 3.3 Drive "Independent canonical target reason" and "A robots block still wins on a cache response" at seams 3+6. Verify the 304 header flag, parse flag, zero directive matches and the source's exact reason. Check robots.txt priority with and without a Page.
- [x] 3.4 Drive "Previous classification survives continue" and "Current classification survives continue with a disabled Rule" at seams 2 and 3+6. Carry the selected interpretation to Page writes through the recorded hooks. Check the newly fetched 304 columns directly and the current title and Health results.
- [x] 3.5 Drive "A disabled query participates in recognition" at seams 2 and 3+6. Compare intact and altered RC1 copies with the same disabled Rule. Check counts and both new Page classifications. Verify the disabled Rule stays out of execution.
- [x] 3.6 Drive "Pre-Health preview keeps the original response checks" and "Pre-Health preview keeps the placeholder results" at seams 2 and 3+6. Continue independent DELETE and WAL fixture copies with the new loopback port and limit 2. Check the requested path, 204 and 304 results, Page columns, three inactive ids and unchanged schema.
- [x] 3.7 Drive "A mixed preview cannot supply a query" at seams 2 and 3+6. Change only the specified non-placeholder query. Verify the current 304 result and absent Health fields. Rerun the refusal cases for invalid preview layouts and the disabled and absent Rule tests.
- [x] 3.8 Update canonical target guidance in `docs/rules.md`. Check the HTML and plain-text cases against seam 3+6 and the Page guide. Verify `linx page` and `linx issues` agree at seam 1 and the 429 and 503 advice remains available.
- [x] 3.9 Review this group's commits for Standards and Spec and refactor with green checks. Verify the Page data dependency and its checks before integration. Run `uv run python scripts/scenario_coverage.py openspec/changes/109-qualify-http-page-evidence/specs/rules/spec.md --release 0.1` and `openspec validate --all --strict` with telemetry off. Record the focused results and any native runs still due separately from scenario collection.
