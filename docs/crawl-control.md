# Crawl control

## Preview a Crawl

In the development checkout, add `--dry-run` to validate the input and inspect
the resolved settings before starting a Crawl.

```sh
linx crawl https://example.org/ --concurrency 2 --dry-run
```

The result includes `dry_run: true`, the `crawl_mode` and the same redacted
`config` a new Crawl would record. A dry run creates no Workspace or Crawl
file. Invalid inputs give the same errors as a regular start.

To validate offline, pair `--dry-run` with `--no-estimate`.

```sh
linx crawl --sitemap https://example.org/sitemap.xml --dry-run --no-estimate
```

This sends no requests in any mode. It still validates a local list or reads
standard input. The estimate has `urls: null`, with basis and confidence
`none`. Using `--no-estimate` alone gives `option_conflict` (exit 2).

### Read the estimate

Follow links mode checks the Seed origin's robots.txt for sitemap addresses.
If it lists none, the preview tries `/sitemap.xml` on that origin. It requests
only robots.txt and sitemap files, one at a time, for up to 50 files or 60
seconds. It checks robots.txt for each origin, including hosts reached
through sitemap redirects. External hosts receive no Basic Auth or custom
request headers.

The preview respects disallow rules even when the command it prepares
includes `--ignore-robots`. A blocked file can leave the estimate incomplete.

Check `estimate.basis` and `estimate.confidence` before using `estimate.urls`.
Follow links mode counts distinct normalised listed URLs in Scope. Confidence
is `medium` even with complete sitemaps. A real Crawl usually finds more Pages
and also requests Resources and External URLs. If a limit interrupts reading or
a file fails, the explanation flags the gap and confidence drops to `low`.
When no sitemap could be read, the count is `null` and the basis and confidence
are `none`. Treat the size of that Crawl as unknown.

List mode counts distinct valid Seeds without sending requests. Its basis is
`list` and confidence is `high`.

Sitemap mode starts from the files you give it. It counts distinct normalised
URLs listed there, even when a filter would keep one from becoming a Page.
The basis is `sitemaps`, as in Follow links mode. Confidence is `high` for a
complete inventory and `low` when a file fails or reading ends at a limit.
A valid empty file counts as read. A missing file counts as failed.
If a redirect reaches an independently queued file, the preview keeps that
file's own request time and redirect allowance. It uses the shallower path
through an index and reads each file once. A redirect loop that crosses
several queued files counts as one failure.

If the network is unavailable and no request gets an HTTP response, the
preview still returns the checked settings and command. Look for
`estimate_unavailable` in `warnings`. The count is `null`, with basis and
confidence `none`. Allow for a large Crawl until you can check its size.
If an HTTP response asks the preview to wait longer than the time left,
the estimate is incomplete. Receiving that response rules out the
`estimate_unavailable` warning.

In all modes, `urls_listed` includes repeated valid entries before filtering.
The counters `sitemaps_read` and `sitemaps_failed` include indexes.

With `--max-urls`, check for `estimate_exceeds_max_urls`. The warning compares
`details.urls` with `details.max_urls`. For Follow links and List modes the
first number is `estimate.urls`. Sitemap mode also counts distinct URLs
requested for files, including redirects and failed requests. A file also
listed as a Seed counts once. Requests for robots.txt policy spend no places.

For example, if `/start` redirects to `/index`, which names `/child`, and
`/child` lists itself, `/a` and `/a#again`, the result has `urls_listed: 3`
and `urls: 2`. Those four distinct addresses need four places in the limit.
The warning compares the known inventory with the limit. Filters may keep
the Crawl from requesting some listed URLs. Links, Resources and further
redirects can add requests. Check the actual Crawl State and stop reason
after running the command.

### Hand off the command

The `command` object gives three forms of the same start. Pass `argv` directly
to a process launcher, or use `sh` for a POSIX shell and `powershell` for
PowerShell. Review the arguments before running them. They start a real Crawl,
including `--detach` if you requested it. The command carries non-default Crawl
settings from both flags and the Workspace. It also keeps explicit flags
that select a default, such as `--check-external` or `--concurrency 5`.
`--auth=` keeps Workspace authentication disabled. `--proxy=` keeps proxy
selection with the environment. The command uses an absolute path for a list
file and preserves the order of repeated inputs.

Check `warnings` before handing the command to another person or agent.

| Code | What to do |
|---|---|
| `estimate_unavailable` | Check network access and repeat the dry run for an estimate. |
| `estimate_exceeds_max_urls` | Raise the limit or narrow the input if the Crawl needs to cover the known URLs. |
| `secrets_redacted` | Supply the secret values securely in place of `***`. |
| `list_from_stdin` | Pipe the original list into `--list -` again. The dry run saves no Seeds. |
| `settings_not_in_command` | Copy the settings named in `details.keys` into the destination Workspace's `openlinx.toml`. |

Proxy variables come from the destination environment. The command carries
an explicit `--proxy` setting but never converts environment variables to flags.

If the Workspace sets `user_agent = "File/1"` and you pass
`--header "User-Agent: Header/1"`, the command keeps the header and lists
`crawl.user_agent` in the settings warning. Keep that value in the destination
`openlinx.toml` so [Internal requests use Header/1 and External requests use File/1](crawling.md#custom-request-headers).
Adding `--user-agent File/1` would change the Internal requests too.

## Crawl State

A new Crawl starts as `running`. It can end as `completed`, `stopped` or `failed`.
If the process ends before recording a result, Status can record the Crawl as
`interrupted`. Resume continues a `stopped`, `failed` or `interrupted` Crawl.
A `completed` Crawl is final.

## Read Crawl status

Use the `crawl_id` from the start result in the same Workspace. These
examples use the [named Workspace](workspace.md#named-workspaces) `shop`.
Replace the example ID with yours.

```sh
linx status --workspace-name shop --crawl 20260927-140312-k3f9
```

You can also pass the absolute `crawl_file` to `--crawl` from any folder.
This works for older files and renamed copies too. Keep using that path,
or the same Workspace and ID, for Status, Stop and Resume.

Omitting `--crawl` selects `latest`, which can be a different site in the
global Workspace. While the writer is creating a Crawl and has yet to
publish the schema, `latest` skips that file. If the writer exits and leaves
an invalid file as the newest Crawl, selection reports `crawl_file_invalid`.
Check `crawl_id`, `state` and `stop_reason` before acting.
See [Selecting a Crawl](crawl-store.md#selecting-a-crawl) for the search rules.
The Resume hint after a URL limit keeps the selection. A Workspace supplied
by name can appear as `--workspace` with its absolute path.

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

- `crawl_id` identifies the selected Crawl. `state` gives its current Crawl
  State and `stop_reason` explains a stop. When present, `hint` suggests a
  next step for this Crawl, such as a Stop or Resume Command.
- `started_at` is the start of the first run. `completed_at` records when the
  Crawl completed. For a failed Crawl, `error` gives its recorded diagnostic
  when available.
- `crawl_mode` is `links` for Follow links mode, `list` for [List mode](crawling.md#list-mode)
  or `sitemap` for [Sitemap mode](crawling.md#sitemap-mode). `seed` gives the first Seed and
  `seed_count` the number of Seeds. These are `null` and 0 until a sitemap supplies a Seed.
  `section_crawl` indicates whether Scope is limited to a site section.
- `urls` gives the discovered, fetched, error, skipped and queued counts.
  `status_classes` groups HTTP responses by class. A fetched 404 counts in
  `fetched` and `4xx`. While running, the counts come from the latest committed
  heartbeat or the starting snapshot, which includes the queued Seeds or
  sitemap files. A busy Store can delay the five-second heartbeat. After the run ends,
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

The Writer attempts a heartbeat every five seconds. In rollback-journal mode, a reader
holding a transaction can delay the commit. The previous snapshot stays visible until
the reader releases the lock and the Writer commits the heartbeat, without waiting for
another tick. The reader must release the lock within the Writer's 30-second wait.
If the wait expires, the Writer reports `crawl_busy` under the
[crawl store's busy-file rules](crawl-store.md#writing-a-crawl).

## Stop a Crawl

In another terminal, request a graceful stop for the Crawl you checked.

```sh
linx stop --workspace-name shop --crawl 20260927-140312-k3f9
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

Resume continues the selected file in place, including a file with the old
`<id>.sqlite` name.

```sh
linx resume --workspace-name shop --crawl 20260927-140312-k3f9
```

Resume keeps the saved Seeds, Scope and request policy. It continues queued
URLs, retries recorded errors and URLs skipped because robots.txt was
unreachable, and fetches robots.txt again for each origin it requests. URLs with
a recorded response keep their results. Proxy environment variables are read
again from the resuming process. In [Sitemap mode](crawling.md#sitemap-mode)
Resume finishes the saved file queue first. It can start with zero Seeds,
for example after a Stop while reading the first index.

If Resume reports `secrets_required` (exit 2), start a new Crawl with the
same input (Seed, URL list or sitemaps). Set the indicated credential in the
[site's own settings file](workspace.md#which-settings-file-applies).
An explicit `--workspace` or `--workspace-name` can select a local or named
Workspace for the new Crawl even when the file is a copy. Without either
flag, Resume suggests a discovered Workspace only if the resolved file is
in its `crawls/` folder. Global selection can identify a named Workspace
from that folder. Resume never recommends the global settings file for
credentials, even when you select its folder with `--workspace`. It also
avoids recommending settings files that are symbolic or hard links.

For an external copy or a legacy file with no known site Workspace, run
`linx init` in a separate empty folder and store the setting there. Avoid
global credentials as other sites can inherit them. Editing settings
cannot restore the redacted values in the old Crawl. The CLI does not
accept `--auth`, `--header` or `--proxy` on Resume in v0.1.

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

Start a new Crawl with `--detach`.

```sh
linx crawl https://shop.example.com/ --workspace-name shop --crawl-name spring --detach
```

To continue a stopped Crawl in the background, give Resume its ID or path.

```sh
linx resume --workspace-name shop --crawl 20260927-140312-k3f9 --detach
```

Save `crawl_id`, `crawl_file` and `log_file` from the start result. The two
paths are absolute. For the new Crawl above, the database is
`spring-<id>.sqlite` and the progress log is `<id>.log` beside it. The result
also gives the run number and the background PID once confirmed.

Run the Status command in `hint` to confirm the final result. The Status and
Stop commands keep any explicit Workspace and use the Crawl ID. If Resume
selected a file by path, they use its absolute path. Paths are quoted for
PowerShell on Windows and for a POSIX shell on Linux and macOS.

A detached Resume appends to `<id>.log` beside the resolved crawl file.
If that name points to the database, a link or a non-regular file, Resume
returns `detach_failed` before starting a child. Resume in the foreground
or give the closed database a separate filename.

If the process exits before recording its run, `detach_failed` gives the log
path. For both Crawl and Resume, the 10-second wait includes time spent starting
the child. If the start is still unconfirmed, `detach_unconfirmed`
accompanies null values for `state` and `pid`. Check Status and the log before
trying again. The crawl file may still be getting created.

A new detached Crawl reserves its ID and creates the log exclusively.
The child checks the reserved database path before creating the file.
If Workspace discovery now points elsewhere, launch fails with `detach_failed`.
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

### Working from an agent sandbox

A sandbox can deny network access or end a child when the session closes.
Ask for network access before starting a Crawl. If the background process
must outlive the session, give the user a command to run from a normal
terminal in the same Workspace. Agree on the site and budget first. Keep
credentials out of shared commands.

```sh
linx crawl https://example.com/ --max-urls 10 --workspace-name example --detach
```

Ask for the returned `crawl_file` or the Workspace and `crawl_id`. With
access to the same files, check Status before reading the summary or
Issues. If the launch result was lost, check for the Crawl before starting
another one. The automated [Hand-off](skill.md) is planned for v0.2.
