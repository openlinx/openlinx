## 1. Internal Links from an entrance

- [x] 1.1 Drive "Incomplete results" at seam 1. Fail on the missing preamble in installed recipes, then add selection and coverage guidance and rerun the test.
- [x] 1.2 Drive "Repeated Link and redirect" at seams 1 and 3. Fail on the missing query, add the reviewed internal Links recipe and its source notice, and verify exit 0 and both exact rows using the installed SQL. Preserve checks for every existing SQL block.
- [x] 1.3 Drive "Disconnected pair" at seam 1. Fail on the missing worked example, then verify the cycle, click counts, distinction from Crawl Depth and retest in the installed text.
- [x] 1.4 Review the group's commits for Standards and Spec at seams 1 and 3. Check evidence limits, provenance and literal rows. Refactor with tests green and follow [the check schedule](../../../CONTRIBUTING.md#checks).

## 2. Access under robots.txt and XML sitemap coverage

- [x] 2.1 Drive "Skipped URL" and "Recorded override" at seams 1 and 3. Start with the missing installed query, then verify the two literal rows on separate Crawls. Prove an initially green guard by filtering to skipped URLs only and restore the correct query.
- [x] 2.2 Drive "Crawler and search engine evidence" at seam 1. Check the missing distinction first, then verify the installed guidance on settings, noindex and the limit of the evidence.
- [x] 2.3 Drive "URL without a Page", "Redirect with HTML" and "CLI limit exposes incomplete results" at seams 1 and 3. Start with the missing query, then check all four rows and the changed redirect row. On one larger Crawl verify that all three installed queries report `truncated=true` at `--limit 100`. Prove initially green guards by removing Page presence or adding SQL `LIMIT 100` one at a time, restoring each query after the failure.
- [x] 2.4 Drive "Missing child and complete comparison", "Distinct escaped paths" and "Source and retest" at seam 1. Check each failure separately before adding the worked values and remaining source and retest guidance. Show how XML `&amp;` becomes `&` while `/a%2Fb` stays distinct from `/a/b`. Verify the source digests, notices and all three installed examples.
- [x] 2.5 Review the group's commits for Standards and Spec at seams 1 and 3. Check that missing evidence stays unknown, retain all existing recipe assertions and refactor only with green tests. Follow [the check schedule](../../../CONTRIBUTING.md#checks).

## 3. Navigation and distribution

- [ ] 3.1 Drive "Project navigation" at seam 1. Fail on missing directions, add the three titles beside the recipes link and verify every heading resolves once, the line budget and valid Commands.
- [ ] 3.2 Drive "Windows project installation" and "Wheel and generator agree" at seams 1 and 8. Compare all six files in both installed trees against a fresh temporary render. Prove green guards with a missing heading and a stale temporary file. Use the existing native checks when due and record outstanding platforms.
- [ ] 3.3 Document "Project navigation" in [the Skill guide](../../../docs/skill.md). Check a sample question against an installed project at seam 1 and run the documentation link test.
- [ ] 3.4 Review the group's commits for Standards and Spec at seams 1 and 8. Verify the six-file layout, keep the repository copy for the release commit and refactor only with green tests. Run `OPENSPEC_TELEMETRY=0 openspec validate 107-add-seo-audit-recipes --strict` and follow [the check schedule](../../../CONTRIBUTING.md#checks).
