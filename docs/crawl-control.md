# Crawl control

## Crawl State

A new Crawl starts as `running`. Its process records `completed` when it reaches the end,
`stopped` on a graceful stop, or `failed` if it cannot continue. A `completed` Crawl is final.
Run `linx resume` to continue a `stopped`, `failed` or `interrupted` Crawl.
It puts the Crawl back into `running` and clears its stop reason.

When Status, Stop or Resume encounters a `running` Crawl, it checks the operating-system
writer claim. If it acquires the claim, it rechecks the state under the SQLite write lock
and records the unowned run as `interrupted` in the same commit as the Crawl State.
The run's `ended_at` stays null. Files from before run timing keep their earlier layout.
When selecting the latest Crawl, a file with an unpublished schema and a held claim is
still being created, so the Command selects the latest published Crawl.

## Read Crawl status

Run `linx status` for the latest Crawl, or use `linx status --crawl <ref>` with a Crawl ID
or a crawl file path. Status reads the committed Store and records an interruption
when it finds an unowned run.
`crawl_id` identifies the selected Crawl, `state` gives its Crawl State, and
`stop_reason` gives the recorded reason when one applies. `started_at` is the
start of the first run. `crawl_mode` is `links` for Follow links mode, including
supported earlier Crawl files. `seed` gives the starting URL in Follow links mode,
`seed_count` gives the number of Seeds, and `section_crawl` indicates a Crawl whose
Scope is limited to a site section.

`urls` gives the discovered, fetched, error, skipped and queued counts.
`status_classes` groups recorded HTTP responses by class, so a fetched 404 contributes
to `fetched` and `4xx`. During a Crawl these counts come from the current run's
latest committed heartbeat, or its admission snapshot before the first heartbeat.
For a new Crawl, the admission snapshot already includes the queued Seed.
The Writer attempts a heartbeat every five seconds. In rollback-journal mode, a reader
holding a transaction can delay the commit. The previous snapshot stays visible until
the reader releases the lock and the Writer commits the heartbeat, without waiting for
another tick. The reader must release the lock within the Writer's 30-second wait.
If the wait expires, the Writer reports `crawl_busy` under the
[crawl store's busy-file rules](crawl-store.md#writing-a-crawl).
A held writer claim keeps the Crawl `running`. If its heartbeat is older than
60 seconds, Status includes a `heartbeat_stale` warning. `heartbeat_age_s` is the age
of the last run's heartbeat, or null until one has been recorded. `pid` and `detached`
describe the last run. `log_file` gives the absolute path when the background log exists.
`stop_requested` is true while a committed Stop for the current run is waiting to be
handled. `paused_since` gives the start of the active network pause from the latest
heartbeat. It is null when that snapshot records no pause or the run has ended.
`rate` is the request rate recorded at that heartbeat, based on up to 60 seconds
of recent activity. For a running Crawl with a positive rate, `eta_s` divides the
remaining queue by the rate and rounds to seconds. The remaining queue is capped by
the number of requests that `max_urls` still allows, including requests already in
flight. Status reads the effective `max_urls` from the Crawl's saved settings. The
estimate is a lower bound when the running Crawl can still discover URLs, as indicated
by `eta_is_lower_bound`.

For a Crawl that has ended, the counts are exact and `rate` and `eta_s` are null.
For a completed Crawl, `completed_at` gives the recorded completion time. For a failed
Crawl, `error` contains the last run's recorded diagnostic, if available.

`elapsed_s` adds the time spent in each run. A running run counts up to the
current time. An interrupted run counts up to its last heartbeat, or contributes
zero before its first heartbeat. `average_rate` divides the number of distinct
URLs with a recorded response or error by that elapsed time. A retried URL
contributes at most once. The rate is null when the elapsed time is zero.

`warnings` lists Status diagnostics such as `heartbeat_stale`. `hint` points to
Stop while running, Summary after completion, and Resume after a stop, failure or
interruption. A stop at the URL limit includes `--max-urls <higher>` in the hint.
Crawl files without run timing can omit the hint.

Both `elapsed_is_approximate` and `average_rate_is_approximate` are true if any
run was interrupted, including after a continuation. Older Crawl files without
recorded run timing report null for elapsed time and average rate.
Older files keep their layout. Missing heartbeat and terminal diagnostics read as null.
Draft heartbeats without a request budget use the recorded counts of fetched and
error URLs for a limited estimate.

## Stop a Crawl

From another terminal in the Workspace, run:

```sh
linx stop --crawl 20261128-120000-a1b2
```

Use the Crawl ID printed by `linx crawl`. With no `--crawl` option, Stop selects `latest`.
The Command records a stop request in the crawl file. The Crawl starts no new requests,
gives requests in flight up to 10 seconds, stores their completed results and runs the
post-crawl passes. Unfinished URLs stay `queued`. If the Crawl is waiting for the network,
it ends the pause without waiting for the next Seed probe. An interrupt or failure that
already determined the outcome retains its stop reason.

After the request commits, Stop waits up to 60 seconds by default. Set `--wait <seconds>`
to choose the wait or `--wait 0` to return after recording the request. The Command prints
`crawl_id`, `state`, `stop_reason` and `stop_requested` and exits with code 0 on success.

- When it observes a completed stop, the result has `state: stopped`, `stop_reason: requested`
  and `stop_requested: false`. The Crawl prints its own result and exits with code 0.
- With `--wait 0` or when the deadline expires while Stop is still waiting, the reply has
  `state: running`, `stop_reason: null` and `stop_requested: true`. The recorded request
  remains in the crawl file for the owner to act on.
- If the Crawl has already ended, Stop reports its state. If the owner died,
  Stop records `interrupted` and returns with `stop_requested` false.

Before an otherwise normal end, the final write checks for a committed Stop under
the same SQLite write lock that Stop uses. If it handles the request there, the
[crawl file](crawl-store.md) records the handling time and run in the same commit
as the end of the Crawl and run.


## Resume a Crawl

```sh
linx resume --crawl 20261128-120000-a1b2 --max-urls 1000
```

Omit `--crawl` to select the latest Crawl. Use `--max-urls` to raise a recorded URL limit
and `--concurrency` or `--rate` to change politeness. Resume restores the saved Seeds,
Scope and request policy. It reads proxy environment variables from the resuming process.
A Crawl recorded without a `content_area` table uses the default Content Area.
A URL with a recorded response needs no repeat request. Resume fetches robots.txt again and
requeues retryable outcomes. Admission publishes the requeue, configuration, run number and
initial counters together. The foreground result includes the new `run` number.

- `crawl_completed` (exit 1) gives a command for starting a new Crawl.
- `limit_reached` (exit 2) gives the URL limit needed to proceed.
- `override_not_allowed` (exit 2) identifies a Crawl option that cannot change on Resume.
- `crawl_locked` (exit 5) means a process still holds the writer claim after a two-second wait.
- `crawl_file_invalid` (exit 6) reports invalid saved Crawl data, including missing Seeds
  and invalid Content Area settings. Detached Resume checks these settings before spawning.

## Run a Crawl in the background

```sh
linx crawl https://site.test --detach
linx status --crawl 20261128-120000-a1b2
linx resume --crawl 20261128-120000-a1b2 --detach
```

The parent validates the command and reserves a new id by opening `<id>.log` exclusively.
The child owns the writer claim and publishes the Crawl and first run in one commit.
For a resumed Crawl, the child publishes the new run using the existing crawl file.
The parent reports the run number, the recorded process id and absolute paths to the
crawl file and log after seeing the child's committed run. The child appends its output
to the log, including progress events and diagnostics.

The child parses the original arguments with the caller's public launcher name.
The Crawl records that invocation, including the launcher and any argument separators.
Each run records the same arguments with the canonical launcher name `linx`.

If the child exits before admission, the parent reports `detach_failed` (exit 1)
and gives the log path. If admission is still pending after 10 seconds, the parent
returns `state` and `pid` as null with `detach_unconfirmed`. Use Status to check again.

On Linux and macOS the child starts in a new session. On Windows it starts in a new
process group with a hidden console. The parent reports `job_may_end_crawl` when the
background process still belongs to a Windows Job or Windows cannot confirm it left
every Job. Whether closing a Job ends the Crawl depends on that Job's settings. Some
agent sandboxes also end their descendants. For a Crawl that needs to survive such a
session, hand the command to the operator to start from a normal terminal.
