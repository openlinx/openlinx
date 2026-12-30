## ADDED Requirements

### Requirement: Check availability before changing a reference

**In short:** The guidance for four Rules starts with the response to verify before editing.

The `how_to_fix` text of each Rule below SHALL put the applicable
conditional advice first. For Internal URLs it SHALL mention
`linx http-rechecks`. Each text SHALL advise respecting applicable
Retry-After instructions, rechecking only at an allowed load and investigating
persistent failures. Keep the general remedy for other outcomes.

| Rule | First check |
|---|---|
| `internal-4xx` | On 429 reduce the request rate and verify the target before removing Links or redirecting a URL. Keep the remedy for confirmed missing or retired content |
| `internal-5xx` | On 503 inspect service availability, maintenance and server logs. A 503 alone cannot establish rate limiting |
| `image-broken` | On 429 or 503 verify the target and the image content before replacing or removing the image |
| `canonical-to-non-indexable` | On target 429 or 503 verify that target before changing the declaration |

A fresh Crawl SHALL record the updated text. Reading or resuming an existing
Crawl SHALL preserve its saved guidance. Rule IDs, evaluation, `reproduce_sql`,
Issue Types, Priorities, Affected URL details and Health Score calculation
SHALL stay unchanged.

#### Scenario: Four conditional instructions
- **WHEN** the current catalogue is read with `linx rules`, `linx rules list` and `linx rules show` for the four IDs
- **THEN** each of the four texts starts with its status-specific check and refers to `linx http-rechecks` for Internal URLs
- **AND** a fresh Crawl saves those same four texts

#### Scenario: Recorded instructions are preserved
- **WHEN** a stopped Crawl with queued work saved `Legacy image guidance.` for `image-broken` and a matching target returned 429
- **THEN** `linx issues image-broken` gives `rule.how_to_fix` equal to `Legacy image guidance.` before and after the recheck reads and Resume

#### Scenario: Recovery removes four specific matches
- **WHEN** two completed Crawls with retries off have the same Page `/to-limit` selecting `/limit` as canonical and the same image Link to `/busy.png`
- **AND** both targets change from 429 to 200, with Indexable HTML at `/limit` and an image at `/busy.png`
- **THEN** among the four Rules the disappearing pairs are exactly `internal-4xx /limit`, `internal-4xx /busy.png`, `image-broken /busy.png` and `canonical-to-non-indexable /to-limit`

#### Scenario: An image URL returns HTML
- **WHEN** the same Page embeds `/s/busy` in two completed Crawls and its response changes from 429 to 200 with `Content-Type: text/html`
- **THEN** `image-broken /s/busy` disappears and the second Crawl retains the image Link and HTML media type

#### Scenario: Independent outcomes survive recovery
- **WHEN** both Crawls in the recovery scenario also have a 503 at `/fail`, a 404 for the image `/missing.png`, a 410 at `/gone` and a canonical from `/to-deny` to a 200 noindex target
- **THEN** both retain `internal-5xx /fail`, `internal-4xx /missing.png`, `image-broken /missing.png`, `internal-4xx /gone`, `canonical-to-non-indexable /to-deny` with reason `noindex` and `canonicalised /to-limit`
