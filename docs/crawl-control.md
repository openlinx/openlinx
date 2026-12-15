# Crawl control

## Crawl State

A new Crawl starts as `running`. It can end as `completed`, `stopped` or `failed`.
If the process ends before recording a result, Status can record the Crawl as
`interrupted`. Resume continues a `stopped`, `failed` or `interrupted` Crawl.
A `completed` Crawl is final.

## Read Crawl status

From the same Workspace, use the Crawl ID printed when you started the Crawl.

```sh
linx status --crawl 20261128-120000-a1b2
```

You can also pass a crawl file path. Omit `--crawl` to select the latest Crawl.
Check `crawl_id`, `state` and `stop_reason` before acting. If you selected a
file by path, use that path in every follow-up Command. For a Crawl selected
from a Workspace, use its reported ID in that Workspace. Keep `--workspace`
if you supplied it.

### Recover a Crawl whose process ended

After the process has exited, run Status again with the same crawl file
path or the same Crawl ID and Workspace. For Crawl files with run history
that supports recovery, Status can record `interrupted` once the writer claim
is free. The exact end time is unknown. The `pid` is the recorded process ID
and may have been reused. A `heartbeat_stale` warning means the last
heartbeat is over 60 seconds old and the Crawl still appears to have a
writer. Recheck Status before deciding whether to stop or resume.

If selection reports `crawl_file_invalid` (exit 6) and says the rollback
journal requires recovery, the Command stops during read-only selection.
Keep the original crawl file and all its sidecars in place.

1. Wait for every process using the original to exit or close the files.
   Keep the original closed throughout recovery. Get the expected Crawl ID
   from the original start result or another trusted record.
2. Confirm that the journal belongs to this crawl file and that the interrupted
   transaction involved only this database. Use a known-good backup or start a
   new Crawl if you are unsure about the pair, if another process can change it,
   or if the transaction used a super-journal across attached databases. A
   super-journal can name files outside the recovery directory.
3. Create a fresh directory outside the Workspace with access limited to you.
   Copy the contents of the crawl file and journal into two new regular files
   named `recovered.sqlite` and `recovered.sqlite-journal`. Leave the source
   files and their other sidecars in place.
4. In that directory, create an empty text file named `empty.sql` and open
   the copy with SQLite. The empty startup file overrides the SQLite shell's
   usual startup script. `-ifexists` requires the copy to exist.

   ```sh
   sqlite3 -batch -bail -init ./empty.sql -ifexists -list ./recovered.sqlite "PRAGMA integrity_check; SELECT id FROM crawl;"
   ```

5. Proceed only if SQLite exits successfully, prints `ok` followed by the
   expected Crawl ID, and reports no errors. SQLite runs these checks after
   applying the journal, so confirm the pair in step 2 first. Then run Status
   on the copy, still in that directory.

   ```sh
   linx status --crawl ./recovered.sqlite --format json
   ```

6. When Status reports the expected Crawl ID and `interrupted`, use the same
   path to resume. Resume can make requests using the saved Crawl settings.

   ```sh
   linx resume --crawl ./recovered.sqlite --format json
   ```

Use the copy's path for every follow-up Command, including Status after
Resume. Use its full path if you change directories. If any check fails,
keep the original pair closed and use a known-good backup or start a new
Crawl.

If Status reports `crawl_busy`, close your read transactions on the crawl
file, wait for other readers to finish, and check again. Keep the crawl file
and its sidecars, including the `.lock` file, in place. If the Crawl is still
running and you want to end it, use [Stop](#stop-a-crawl). When Status shows
`interrupted`, use [Resume](#resume-a-crawl) with the same path or the same
Crawl ID and Workspace. If an earlier development Crawl cannot record an
interruption and Resume reports `crawl_file_invalid`, keep the old crawl
file and start a new Crawl.

### Read the result

- `started_at` is the start of the first run. `completed_at` records when the
  Crawl completed. For a failed Crawl, `error` gives its recorded diagnostic
  when available.
- `crawl_mode` is `links` for Follow links mode. `seed` gives the starting URL,
  `seed_count` the number of Seeds, and `section_crawl` whether Scope is limited
  to a site section.
- `urls` gives the discovered, fetched, error, skipped and queued counts.
  `status_classes` groups HTTP responses by class. A fetched 404 counts in
  `fetched` and `4xx`. While running, the counts come from the latest committed
  heartbeat or the starting snapshot, which includes the queued Seed for a new
  Crawl. A busy Store can delay the five-second heartbeat. After the run ends,
  Status counts directly from the Store.
- `pid` and `detached` describe the last run. `log_file` gives the absolute
  path if a background log exists. `heartbeat_age_s` is null until a heartbeat
  is recorded. `paused_since` shows when the current network pause began, once
  a heartbeat records it. `stop_requested` shows a pending Stop for the current
  run. See `warnings` for Status diagnostics.
- `rate` uses up to 60 seconds of recent activity. With a positive rate,
  `eta_s` estimates the seconds needed for the queued URLs within the remaining
  `max_urls` budget. The budget counts requests already in flight.
  `eta_is_lower_bound` indicates that the Crawl can still discover URLs.
  `rate` and `eta_s` are null after the run ends.
- `elapsed_s` adds the time spent in all runs. An interrupted run contributes
  time through its last heartbeat, or zero before its first heartbeat.
  `average_rate` divides the number of distinct URLs with a recorded response
  or error by the elapsed time. It is null when that time is zero. If any run
  was interrupted, `elapsed_is_approximate` and `average_rate_is_approximate`
  stay true after Resume. Earlier crawl files can omit the hint or report null
  for unavailable timings and progress.

### Writer ownership and timing

After selection succeeds, Status, Stop and Resume can check the operating-system writer
claim for a `running` Crawl. With the writer claim and the SQLite write lock, the Command
rechecks the Crawl State. If it is still `running` and the file supports run history, the
Command records the interruption and Crawl State in the same commit. The run's
`ended_at` stays null. Files from before run timing keep their earlier layout.

Selection reads the crawl file in read-only mode. After selection, Stop can
write a request and may record an interruption while it waits. Status and
Resume can also record an interruption. When a Command opens the file for
writing, SQLite can apply a rollback journal before the Command rechecks the
Crawl ID.

The writer claim coordinates OpenLinx writers, and SQLite locks coordinate
database connections. Keep the crawl file and its sidecars where only trusted
users and processes can modify or replace them throughout the Command and any
detached run. If you cannot confirm where the files came from and that the
journal belongs to this crawl file, leave the original pair closed and use a
known-good backup or start a new Crawl. For a trusted pair that needs recovery,
[recover a separate copy and verify it](#recover-a-crawl-whose-process-ended)
before using the copy's path with Status or Resume.

When selecting the latest Crawl, a file with an unpublished schema and a held claim is
still being created, so the Command selects the latest published Crawl.

The Writer attempts a heartbeat every five seconds. In rollback-journal mode, a reader
holding a transaction can delay the commit. The previous snapshot stays visible until
the reader releases the lock and the Writer commits the heartbeat, without waiting for
another tick. The reader must release the lock within the Writer's 30-second wait.
If the wait expires, the Writer reports `crawl_busy` under the
[crawl store's busy-file rules](crawl-store.md#writing-a-crawl).

## Stop a Crawl

In another terminal in the Workspace, request a graceful stop.

```sh
linx stop --crawl 20261128-120000-a1b2
```

The Crawl stops issuing new requests, gives requests in flight up to 10 seconds,
stores their results and runs the post-crawl passes. Unfinished URLs stay queued.
A network pause ends without waiting for the next Seed probe.

Stop waits up to 60 seconds by default after recording the request. Use
`--wait <seconds>` to choose the wait or `--wait 0` to return as soon as the
request is recorded. The result gives `crawl_id`, `state`, `stop_reason` and
`stop_requested`. Use Status to confirm the outcome before resuming.
A graceful stop normally records `stopped` with `stop_reason` set to
`requested`. If the Crawl already ended, Stop reports its Crawl State.

For Crawl files that record run timing, Stop waits for the run that received the
request. If Resume starts another run and Stop observes the original run's
end within the wait limit, Stop reports that run's outcome. Status shows the
current run.

Before an otherwise normal end, the final write checks for a committed Stop under
the same SQLite write lock that Stop uses. If it handles the request there, the
[crawl file](crawl-store.md) records the handling time and run in the same commit
as the end of the Crawl and run.

## Resume a Crawl

If you selected a file by path, pass that path to Resume. For a Crawl
selected from a Workspace, use its ID in the same Workspace.

```sh
linx resume --crawl 20261128-120000-a1b2
```

Resume keeps the saved Seeds, Scope and request policy. It continues queued
URLs, retries recorded errors and URLs skipped because robots.txt was
unreachable, and fetches robots.txt again for each origin it requests. URLs with
a recorded response keep their results. Proxy environment variables are read
again from the resuming process.

If Resume reports `secrets_required` (exit 2), set the indicated credential
in the Workspace settings file named by the hint. Start a new Crawl of the same
Seed with `linx crawl <url>`. Use `--workspace` to select that Workspace when
running from elsewhere. The previous Crawl remains available for queries.

If the Crawl reached its URL limit, follow the hint from Status or
`limit_reached` and pass a higher `--max-urls`. Use `--concurrency` or `--rate`
to change politeness. If Resume reports `crawl_locked`, recheck Status and wait
for the current owner to finish. If it reports `crawl_file_invalid`, use the
reported path to identify the affected file.

The result includes the new `run` number. To check the outcome, use Status
with the same selection. Once it shows `completed`, check the URL counts and
run Summary with the same path or Crawl ID and Workspace. For a
`stopped` or `failed` Crawl, check `stop_reason`, `error` and the background
log if present.

A Crawl recorded without a `content_area` table uses the default Content Area.
Admission publishes the requeue, configuration, run number and initial
counters together.

- `crawl_completed` (exit 1) gives a command for starting a new Crawl.
- `limit_reached` (exit 2) gives the URL limit needed to proceed.
- `invalid_value` (exit 2) names a refused setting override in `details.key`.
- `override_not_allowed` (exit 2) reports a Crawl change that Resume refuses.
  For a setting override, `details.key` gives its dotted key.
- `crawl_locked` (exit 5) means a process still holds the writer claim after a two-second wait.
- `crawl_file_invalid` (exit 6) reports invalid saved Crawl data, including missing Seeds
  and invalid Content Area settings. Detached Resume checks these settings before spawning.

## Run a Crawl in the background

```sh
linx crawl https://site.test --detach
linx resume --crawl 20261128-120000-a1b2 --detach
```

Keep the returned `crawl_id` and `log_file`. The start result gives the run
number, the background PID once confirmed, and absolute paths to the crawl
file and log. The log contains progress and diagnostics. A detached Resume
appends to an existing log. The Status and Stop commands in the hint keep an
explicit Workspace and use the selected file's absolute path when Resume
selected it by path. For a new Crawl or a Workspace selection, the commands
use the Crawl ID. Run the Status command in `hint` to confirm the final
result. Paths in these commands are quoted for PowerShell on Windows and
for a POSIX shell on Linux and macOS.

If the process exits before recording its run, `detach_failed` gives the log
path. If the start is still unconfirmed after 10 seconds, `detach_unconfirmed`
accompanies null values for `state` and `pid`. Check Status and the log before
trying again. The crawl file may still be getting created.

A new detached Crawl reserves its ID by creating the log exclusively.
The reservation time supplies the Crawl ID and the start time of its first run,
so `elapsed_s` for that run includes the child process launch. The child owns
the writer claim. It records the original invocation on the
Crawl and uses the canonical `linx` launcher name in the run history.

On Linux and macOS the child starts in a new session. On Windows it starts
in a new process group with a hidden console.
`job_may_end_crawl` warns that a Windows Job may end the background
process when it closes. For a Crawl that must survive the launching session,
use a normal terminal if you receive this warning or your environment ends
background processes.
