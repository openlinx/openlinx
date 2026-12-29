## Purpose

The installed Skill helps an agent check internal Links, robots.txt and XML
sitemap coverage against one selected Crawl and recognise missing evidence.

## ADDED Requirements

### Requirement: Evidence from a selected Crawl

**In short:** The recipes SHALL identify the Crawl and explain when a missing result is inconclusive.

#### Scenario: Incomplete results

- **WHEN** the installed `references/recipes.md` is read before the first worked question
- **THEN** the guidance names `--crawl`, `Workspace`, `Seed`, `Scope`, `crawl.state` and `truncated` and says "If results are truncated, leave absence unconfirmed."

#### Scenario: CLI limit exposes incomplete results

On a separate local site, `/` links once to each of `/closed/000` through
`/closed/100`, `/a%2fb` and `/a/b`. The site's robots.txt returns 200 with
`User-agent: *` and `Disallow: /closed/`. The Seed `/` and both allowed targets
serve HTML with status 200. There are no other Links. The Crawl completes
with `--max-urls 120` and the default robots.txt settings.

- **WHEN** each of the three installed queries runs with `linx sql --crawl <id> --file <file> --limit 100` on this Crawl
- **THEN** each exits with code 0 and reports `row_count=100` and `truncated=true`

### Requirement: Internal Links from an entrance

**In short:** The Skill SHALL distinguish occurrences of a hyperlink from reachability.

For these scenarios, the local site serves HTML with status 200 at `/` and
`/boots`. Its only hyperlinks are two from `/` to `/old` and one from `/` to
`/closed`. The response at `/old` is 301 with `Location: /boots` and no HTML.
The site's robots.txt returns 200 with `User-agent: *` and `Disallow: /closed`.
The Crawl starts at `/` and completes with default robots.txt settings.
Each SQL scenario runs the installed query with `linx sql` and the explicit
Crawl ID. Paths in expected rows stand for absolute URLs on this site.

#### Scenario: Repeated Link and redirect

- **WHEN** the internal Links query runs on the local site Crawl
- **THEN** it exits with code 0 and returns exactly `[["/","/closed",1,null],["/","/old",2,"/boots"]]` in source, target, occurrence count and next redirect target order

#### Scenario: Disconnected pair

- **WHEN** the installed internal Links guidance is read
- **THEN** the example identifies `/a → /b → /a` as `unreachable from /`, counts `1 click per hyperlink` and `0 clicks per HTTP redirect` and distinguishes this count from `Crawl Depth`

### Requirement: Access under robots.txt

**In short:** The Skill SHALL retain the robots.txt decision and the observed HTTP response separately.

#### Scenario: Skipped URL

- **WHEN** the robots.txt query runs on the local site Crawl
- **THEN** it exits with code 0 and returns exactly `[["/closed","ok",1,"blocked_by_robots_txt",null]]`

#### Scenario: Recorded override

- **WHEN** the same query runs on a separate Crawl with `--ignore-robots` and `/closed` serving HTML with status 200
- **THEN** it exits with code 0 and returns exactly `[["/closed","ok",1,null,200]]`

#### Scenario: Crawler and search engine evidence

- **WHEN** the installed robots.txt guidance is read
- **THEN** it names `origin`, `robots_user_agent`, `ignore_robots` and `noindex` and says "A skipped URL gives no evidence of search engine indexing."

### Requirement: XML sitemap coverage

**In short:** The Skill SHALL keep Internal URLs without a Page and compare the owner's list with the supplied sitemaps in both directions.

The query SHALL give the URL, its HTTP status, `has_page` (1 for a Page,
0 otherwise) and its Indexability Status. A missing Page SHALL have a null
Indexability Status.

#### Scenario: URL without a Page

- **WHEN** the XML sitemap query runs on the local site Crawl
- **THEN** it exits with code 0 and returns exactly `[["/",200,1,null],["/boots",200,1,null],["/closed",null,0,null],["/old",301,0,null]]`

#### Scenario: Redirect with HTML

- **WHEN** the same query runs on a separate Crawl where `/old` serves `text/html` with body `<title>Moved</title>` and the same 301 and Location
- **THEN** the row for `/old` is `["/old",301,1,"redirected"]`

#### Scenario: Missing child and complete comparison

- **WHEN** the installed example compares `wanted = /boots, /new` with `child 1 = /boots, /old`
- **THEN** it shows `child 2 unavailable → missing unknown`, `child 2 = /boots → missing /new, extra /old` and `/new absent from Crawl → response unknown`

#### Scenario: Distinct escaped paths

- **WHEN** the installed XML sitemap example reads `https://site.test/a%2Fb?x=1&amp;y=2` from a `loc` element
- **THEN** it shows `https://site.test/a%2Fb?x=1&y=2` as the URL and says "Keep /a%2Fb and /a/b distinct."

### Requirement: Three topics in one Skill

**In short:** The Skill SHALL direct each question to one self-contained recipe in the same installation.

#### Scenario: Project navigation

- **WHEN** `linx skill install --target codex --project` runs in an empty project
- **THEN** `SKILL.md` points to `references/recipes.md` with the titles `Internal Links from an entrance`, `Access under robots.txt` and `XML sitemap coverage`, each present once as a level-two heading in that file

#### Scenario: Source and retest

- **WHEN** each of the three installed topics is read
- **THEN** it has one fenced `sql` block, a `Source` naming the guide and version, and a `Retest` instruction

#### Scenario: Windows project installation

- **WHEN** `linx skill install --target claude --project` runs in an empty Windows project named `Site проверка`
- **THEN** `.claude\skills\openlinx\references\recipes.md` contains the UTF-8 heading `## XML sitemap coverage`

#### Scenario: Wheel and generator agree

- **WHEN** a locally built wheel installs the Skill for Codex and Claude Code in an empty project
- **THEN** each installed tree matches the six files produced by `scripts/generate_skill.py` in a fresh directory from the same source revision, byte for byte
