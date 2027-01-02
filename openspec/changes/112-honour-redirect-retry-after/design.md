## Context

A response can pause its host and cause a request elsewhere. Keep the
deadline at the boundary that knows when the response ended. Apply it
where the Crawl knows which request the redirect actually caused.
See the [problem](proposal.md#why) and [observable schedule](specs/fetching/spec.md).

## Goals / Non-Goals

Keep one HTTP timing policy, one durable frontier in SQLite and the
existing writer and request limits. No change to the transport's one-hop
contract or a plugin's Page view. No new public fields, sidecar or Clock.

## Decisions

### D1. Measure the deadline once

**In short:** Derive the target deadline and the host pause from the same observation.

At the end of an attempt, the Requester already evaluates the header
against the wall clock and applies the cap. Retain the corresponding
monotonic deadline for a redirect in the final attempt result before
releasing the permits. Pass it to the code that resolves the next hop.
Keep the RateGate pause on the responding host. An equivalent or longer
pause on the same host already protects that request.

Recomputing a delay from stored headers would add time spent preparing
the response and waiting for the writer. Moving the pause to the target
host would release the source early and delay unrelated destinations.
Neither follows the [meaning of the header](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3).

### D2. Bind a cross-host wait to the transition into the queue

**In short:** Only a redirect that puts the target in the queue can give it a deadline.

Pass the deadline through the redirect record. The writer already
measures the change in queued URLs for each upsert. Use the change
for this single target, separately from any Links in the response.
For a positive transition, store the deadline by target ID in a
connection-local temporary table in the same writer unit. Initialisation,
writes and reads use SQLAlchemy Core in the Store. Build the per-URL
statements once. Match the temporary origin claims' lifetime of one run.
Expose deadlines with the bounded frontier batches. Avoid a separate
lookup per URL. Allow expired entries to be discarded in batches.

A Resource or shorter path can replace provenance on a URL that was
already queued. Neither the final provenance nor `redirect_url_id`
can establish the transition. A second in-memory queue would duplicate
the frontier, grow with the number of redirects and escape writer rollback.

### D3. Leave waiting URLs available to Stop

**In short:** Continue scanning for work before waiting on a deadline.

Before taking task or network capacity, defer a target whose deadline
is still ahead. Continue within and beyond the current batch. Keep the
earliest relevant deadline for a pass. Recheck the injected Clock after
other work. Skip the wait if a normal decision can already refuse the
request, including an exhausted URL limit. Leave request accounting
and decisions about skips to the existing code.

Keep the barrier for followed URLs and the Seed's Redirect Chain.
A Checked URL outside that chain may wait across Crawl Depths. Revisit
it on the existing sweep after checked requests and outcomes settle.
When only deferred work remains, wake on its earliest due time, Stop,
refusal or relevant work completing. Re-read the frontier so a change of
Crawl Depth or a completed target is honoured. Never treat a deadline
as a failed attempt or a reason to close the Seed's Redirect Chain.

Sleeping in each URL task would tie up bounded capacity and could
prevent a later, ready URL from reaching the network. Returning early
from the depth loop without a wake condition could spin or finish early.

### D4. Keep robots.txt redirects in their loader

**In short:** Apply the same deadline to the next robots.txt request before taking a slot.

The robots.txt loader follows its own short Redirect Chain. Pass the
deadline with the response to the next request. Use the Requester's
interruptible wait before entering its existing gates. Re-evaluate the
target's request identity as today. The verdict still applies to the
original origin, including when a different host supplied the file.
Putting these hops in the URL frontier would change the URL budget
and the recorded Crawl.

### D5. Bound deadlines to the current run

**In short:** Stop keeps the unrequested URL and ends the run's timers.

Resume uses the persisted queue, new origin checks and a fresh RateGate.
A monotonic instant has no portable meaning across processes. Deriving
remaining seconds from saved wall-clock times would also assign waits
to independently queued URLs whose provenance changed. A durable
deadline would need a separate schema and compatibility decision.

## Test seams

Use the [Crawl Service timing seam](../../../docs/testing.md) with the
existing FakeClock, FakeFetcher, StopSignal and real Store. Assert
request order, virtual start times and literal SQL rows. Use the real
clock for the existing local HTTP cases. No new doubles or seams.

## Risks / Trade-offs

- The common case has no delay. Inspect a large frontier with no waits
  and a mixed one. Avoid scanning the whole frontier for every deadline.
- The writer may replay a unit. The temporary row and its URL must
  remain in the same transaction. Use no external timer callback in the unit.
- A wait may outlast a request deadline. The watchdog starts at the
  actual attempt and covers only that attempt.

## Migration Plan

There is no data migration. Closing the writer discards temporary state.
An older binary can read the same Crawl and uses its own timing policy.
