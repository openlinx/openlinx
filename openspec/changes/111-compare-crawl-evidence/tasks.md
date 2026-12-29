## 1. Follow the requested URLs through two files

For each [scenario](specs/crawl-diff/spec.md) below, name the test after
the scenario. Start with one failing test at the indicated
[seam](../../../docs/testing.md#seams), pass it with the smallest change
and run the affected tests before the next case. For a guard that starts
green, show a failing mutation, restore green and record the mutation in
the commit. Use literal expectations and real temporary Stores. Double
only the documented boundaries. Keep related documentation in the same
outcome. Follow the [focused checks](../../../CONTRIBUTING.md#checks)
for each commit and affected consumers. CI runs the full suite on PRs.

- [x] 1.1 Drive "Reverse the file order" and "A partial response still changes the HTTP result" at seam 2 with inputs from seams 3+6. Introduce the service, share the Store's explicit path selection and pin both reads. Verify the ordered ids, states and 200 → 206 result. Run the existing selection and reading tests.
- [x] 1.2 Drive "Exact keys survive validation" and "Missing on both sides" at seam 2. Join by exact URL and check the ordered distinct rows, including keys without a match.
- [x] 1.3 Drive "A skipped URL has a cause", "Coverage takes precedence over fetch state", "No response code", and "Incomplete evidence on a 200" at seam 2. Read the stored fields and check coverage precedence, nullable codes, skip reason and independent HTTP result.
- [x] 1.4 Drive "Copies of one Crawl before and after Resume", "Empty inventory", and "Reject ambiguous input without disclosure" at seam 2. Check both a repeated path and a renamed copy. Verify the error code, no partial result and no reflected marker.
- [x] 1.5 Drive "Read-only offline Crawl Diff" at seams 2 and 3+6. Compare explicit paths outside a Workspace. Check the request log, input bytes and returned fields.
- [x] 1.6 Document the service inputs and coverage in `docs/querying.md`. Add the test modules to `docs/testing.md` and check the example against the seam 2 results.
- [ ] 1.7 Review this group's commits for Standards and Spec. Check file identity, Store errors, exact keys and existing selection consumers. Refactor with green checks.

## 2. Distinguish an observed change from a missing Page

- [ ] 2.1 Drive "Equal counts hide a moved directive" and "Missing evidence and a confirmed addition coexist" at seam 2 with real Crawls from seams 3+6. Read the saved pass and directive flags. Check all five counts as well as the ordered results.
- [ ] 2.2 Drive "A partial response cannot clear a directive", "HTML becomes a PDF", and "A media type change hides a saved Issue" at seams 3+6 and 2. Verify responses, Page presence and saved hits before checking zero confirmed removals.
- [ ] 2.3 Drive "A changed canonical with unchanged text", "Missing and conflicting declarations", and "No text was measured" at seam 2. Check canonical pairs, the measured null target and independent hash results.
- [ ] 2.4 Drive "No directive measurement", "A reduced export drops a match", and "A stale match survives the flags" at seam 2. Check each prepared flag and hit count at seam 6 on separate fixture copies. Verify null qualification and independent canonical evidence.
- [ ] 2.5 Drive "A disabled Rule cannot demonstrate removal", "Different Rule implementation under the same id", and "Matching unrecognised definitions" at seam 2. Qualify definitions as data and assert each reason, including a stored statement that could not execute.
- [ ] 2.6 Drive "The measured origin switches between Crawls" at seams 3+6 and 2. Verify the two ports and undiscovered leaves, then the four coverage values and five counts.
- [ ] 2.7 Drive "One committed view throughout a read" at seam 2. Interleave a Writer commit between batches in WAL as in [D6](design.md#d6-exercise-real-saved-crawls-through-existing-seams). Verify the three pending URLs and the next call's 103 measurements.
- [ ] 2.8 Add the moved directive and media type examples to `docs/querying.md`. Check each outcome against the seam 2 tests and update the test map.
- [ ] 2.9 Review this group's commits for Standards and Spec. Check real inputs, pass evidence, snapshot boundaries and counts. Refactor with green checks.

## 3. Check how each measurement was made

- [ ] 3.1 Drive "Robots policy changes on a fixed list", "Link normalisation changed", and "Method order and missing evidence" at seam 2. Compare the resolved Scope and relevant settings. Verify the first reason for each measurement while preserving HTTP and coverage.
- [ ] 3.2 Drive "Different effective User-Agent headers", "The dedicated User-Agent wins", and "Missing request policy" at seam 2. Check both User-Agent choices against request logs at seams 3+6. Verify that concurrency alone is immaterial.
- [ ] 3.3 Drive "Different virtual hosts at the same URLs" and "Different language requests" at seams 3+6 and 2. Check the effective fields at the server, both responses with and without Vary, and the unresolved counts.
- [ ] 3.4 Drive "Equivalent field spelling and order", "Explicit Host matches the default", "Empty language field versus omission", and "Reordered language occurrences" at seam 2. Verify Host generation per URL and ordered language values, including an explicit empty value.
- [ ] 3.5 Drive "Historical header list unavailable", "Unidentified default on Resume", and "A preview file cannot establish its request default" at seam 2. Check missing or ambiguous header evidence, an actual second run and a completed copy of the preview fixture without a run table.
- [ ] 3.6 Drive "An updated robots file and a retained skip after Resume" at seams 3+6 and 2. Use an explicit User-Agent. Verify the retained skip, the changed robots file and the two independent measurements despite equal Rule counts.
- [ ] 3.7 Drive "A different Content Area preserves the robots observation" at seams 3+6 and 2. Keep the two HTML bodies fixed apart from the directive and verify both hash observations and the independent addition.
- [ ] 3.8 Document the method fields and remaining uncertainty in `docs/querying.md`. Check the examples for a changed Content Area and Resume against seam 2. Update the test map.
- [ ] 3.9 Review this group's commits for Standards and Spec. Check effective settings, missing defaults, preview handling and disclosure of values. Refactor with green checks.

## 4. Compare Exact Duplicate groups and their direct peers

- [ ] 4.1 Drive "One changed Page dissolves one group", "Reverse the text edit", and "A pair keeps its members after rewriting" at seam 2. Read saved membership and verify both URL counts and distinct pairs, including the unchanged group with new text.
- [ ] 4.2 Drive "Same size with different members" and "One group splits into two" at seam 2. Compare the sorted sets and represented keys. Verify two changed pairs for the split with no individual hit changes.
- [ ] 4.3 Drive "A missing peer outside the requested list", "A missing member and its measured peer", and "A partial singleton next to a complete singleton" at seam 2. Include unrequested members and verify the reason, first unresolved URL, null versus empty sets and URL counts.
- [ ] 4.4 Drive "Newly non-indexable member", "A third member leaves two saved hits", and "Changed extraction" at seam 2 using seams 3+6 for Indexability and text. Verify peer eligibility and the precedence of the Content Area change.
- [ ] 4.5 Drive "An empty result after export" and "A reduced group with an adjusted count" at seam 2. On fixture copies verify the remaining rows at seam 6 and require inconsistency even with an adjusted count.
- [ ] 4.6 Drive "Contradictory saved detail" and "An orphaned hit" at seam 2. Check the claimed and measured hashes, typed sizes, repeated keys and a saved hit without a Page. Keep the independent hash result.
- [ ] 4.7 Drive "Two versions of Exact Duplicate membership", "A 206 outside the current group", and "A saved RC1 peer has a partial response" at seam 2. Use the genuine RC1 definition from the archived test fixture and the current definition. Verify the two populations and details at seam 6 before checking the reason and full sets.
- [ ] 4.8 Drive "A separate addition survives a Rule change" at seams 3+6 and 2. Keep the three responses and hashes fixed, add the header on the control Page and verify a single confirmed addition alongside the unresolved pair.
- [ ] 4.9 Drive "Two competing extraction settings in one file", "Missing pass timestamp", "Older file with known method lacks Health fields", and "A stored pass cannot qualify a stopped or running Crawl" at seam 2. Verify reason precedence across all four measurements, including a preview copy with explicit request fields and a real Resume boundary.
- [ ] 4.10 Drive "Release both files on Windows" and "Release the first file after a Windows error" at seam 2. Exercise immediate renames after both returns. Verify the two nodes ran without skips on native Windows in the regular CI run. Keep this verification open until that result arrives.
- [ ] 4.11 Check the split from task 4.2 at seam 2 with a larger fixture. Inspect query plans and the statement count as the number of requested members grows. Verify bounded batches, shared groups and no full scan per key.
- [ ] 4.12 Document the two populations, direct peer checks, pair counts and limits in `docs/querying.md`. Verify the RC1 and control examples against seam 2, update `docs/testing.md` and run the documentation link tests.
- [ ] 4.13 Review this group's commits for Standards and Spec. Check scenario coverage, the two recognised definitions, group cost and unchanged readers. Refactor with green checks and validate the change with strict OpenSpec checks.
