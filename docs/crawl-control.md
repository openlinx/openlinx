# Crawl control

## Crawl State

A new Crawl starts as `running`. Its process records `completed` when it reaches the end,
`stopped` on a graceful stop, or `failed` if it cannot continue. A `completed` Crawl is final.
The [Crawl Service can continue](crawling.md#continuing-a-crawl) a `stopped` or `failed` Crawl,
which puts it back into `running` and clears its stop reason. A process that dies before it
records an end leaves the file `running`. Detecting these Crawls as `interrupted` and
continuing them with `linx resume` are planned separately.

## Read Crawl status

Run `linx status` for the latest Crawl, or use `linx status --crawl <ref>` with a Crawl ID
or a crawl file path. This reads the selected Store without writing to it.
`crawl_mode` is `links` for Follow links mode, including supported earlier Crawl files.

`urls` gives the discovered, fetched, error, skipped and queued counts.
`status_classes` groups recorded HTTP responses by class, so a fetched 404 contributes
to `fetched` and `4xx`. During a Crawl these counts come from the current run's
latest committed heartbeat, or its admission snapshot before the first heartbeat.
The Writer attempts a heartbeat every five seconds. In rollback-journal mode, a reader
holding a transaction can delay the commit. The previous snapshot stays visible until
the reader releases the lock and the Writer commits the heartbeat, without waiting for
another tick. The reader must release the lock within the Writer's 30-second wait.
If the wait expires, the Writer reports `crawl_busy` under the
[crawl store's busy-file rules](crawl-store.md#writing-a-crawl).
The planned `heartbeat_stale` warning requires a live process holding the Writer claim
and a heartbeat older than 60 seconds.
`rate` is the request rate recorded at that heartbeat, based on up to 60 seconds
of recent activity. For a running Crawl without a URL limit and with a positive rate,
`eta_s` is the queued count divided by the rate, rounded to seconds. Older Crawl files
without heartbeat snapshots report null for these fields while running.

For a Crawl that has ended, the counts are exact and `rate` and `eta_s` are null.
For a completed Crawl, `completed_at` gives the recorded completion time.

`elapsed_s` adds the time spent in each run. A running run counts up to the
current time. An interrupted run counts up to its last heartbeat, or contributes
zero before its first heartbeat. `average_rate` divides the number of distinct
URLs with a recorded response or error by that elapsed time. A retried URL
contributes at most once. The rate is null when the elapsed time is zero.

Both `elapsed_is_approximate` and `average_rate_is_approximate` are true if any
run was interrupted, including after a continuation. Older Crawl files without
recorded run timing report null for elapsed time and average rate.

## Stop a foreground Crawl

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
- If the Crawl has already ended when Stop is ready to record the request, the Command
  reports its state and leaves the crawl file unchanged. Repeating Stop on a `completed`
  Crawl gives the same result.

The [crawl file](crawl-store.md) records which run handled a request and when.
