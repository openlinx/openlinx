# Benchmarks

Measured capacity, and the machine each number was measured on. Benchmarks run by
hand, outside the regular CI gate and `scripts/check.py`. The TLS measurement also
uses the one-off throwaway workflow required by 022 task 6.4.

## Links layout

The protocol below was recorded before the 20,000-Page runs for tasks 030.10.1
and 026.1.3. Each trial starts with a fresh Crawl on the same filesystem and
writes the same 466 Links to 367 targets per Page. The Writer resolves the
target URL to its id inside the Link insert. Run the trials sequentially in
order **A B C D D C B A**, with journal mode and SQLite page size held fixed.
The workload has four shared templates and Page-specific Links. It includes
repeated navigation and footer Links, image alt text, mostly repeated anchor
text with some unique anchors, and a mix of followed and nofollow Links.

| Layout | Link rows | Secondary indexes |
|---|---|---|
| A | Rowid table, with the composite primary key | `target_url_id`, `(type, target_url_id)` |
| B | `WITHOUT ROWID` table | `target_url_id`, `(type, target_url_id)` |
| C | `WITHOUT ROWID` table | `(target_url_id, type)` |
| D | Narrow `WITHOUT ROWID` rows, with attributes in an 8-byte BLAKE2b dictionary and the same public columns exposed by a view | `(target_url_id, type)` |

For each layout use total attempted Pages divided by total write time across
its two trials, mean on-disk bytes, and the higher of the two inlink p95 values.
Among A, B and C, treat rates within 5% of the fastest as tied and take the
smallest Crawl file. D wins over that choice only if it uses at least 30% fewer
Link bytes, its Pages/s is at least 90% of the other layout's, and its inlink p95
is below 100 ms. Use SQLite `dbstat` for Link bytes, including the Link table,
its indexes and D's dictionary. Use the complete SQLite file's logical size
after the Writer has closed for the file-size tiebreaker.

The reader waits one second between live inlink queries. It cycles through
220 hyperlink targets in the first of four templates. The first 80 are
repeated in the template footer. Each query fetches up to 50 Links in source
and ordinal order. The p95 is the nearest rank among successful reads with
rows, including connection and query time. Reader errors and busy results
are counted separately. Every 997th Page unit attempts a duplicate Link
primary key after inserting its Links. Each full trial verifies exactly 20
such failures, zero partial rows, 19,980 stored Pages and 9,310,680 Links. It
also checks SQLite integrity, foreign keys, and a sampled Link's target,
anchor and position. Peak RSS is for the harness process, including the
prepared workload, Writer thread and SQLite mappings. The reader runs in a
separate process. The RSS and WAL peaks are sampled every 200 ms during the
timed write.

Run a short functional check first, then the measured series on a quiet
machine. Keep the scratch files on the filesystem under test. On a shared
Linux machine, the team can run the series and other heavy jobs under
`flock "$BENCH_LOCK"` with a lock path agreed locally.

```bash
scratch=${OPENLINX_BENCH_DIR:-.cache/writer-layouts}
mkdir -p "$scratch"
for layout in A B C D; do
  uv run --locked python scripts/writer_throughput.py \
    --pages 105 --layout "$layout" --work-dir "$scratch" \
    > "$scratch/smoke-$layout.json" || exit
done
jq -es 'length == 4 and all(.[]; .atomicity.ok and .atomicity.link_rows == 48930)
  and ([.[].atomicity.payload_sha256] | unique | length) == 1' \
  "$scratch"/smoke-{A,B,C,D}.json

probe=0
for layout in A B C D D C B A; do
  probe=$((probe + 1))
  uv run --locked python scripts/writer_throughput.py \
    --pages 20000 --layout "$layout" --work-dir "$scratch" \
    > "$scratch/layout-$probe-$layout.json" || exit
done
```

In the functional check each layout stored 105 Pages and 48,930 Links. All
four had identical SHA-256 values for the ordered public Link rows
(`c779dd9811a090639ce7d5fb434bc5fe575936bc87a94ffec1bba2374e17dddd`),
with SQLite integrity `ok` and zero foreign-key violations. The short check
establishes data equivalence and schema integrity.

### Results, 2026-12-10

The machine was an AMD Ryzen 5 5500U (six cores, twelve threads), with 14.9 GiB
RAM and a WD PC SN530 NVMe SSD. It ran Linux 7.3.6-11-omarchy, Python 3.14.10
and SQLite 3.54.1. All eight fresh databases used 4 KiB pages and WAL on Btrfs
with `compress=zstd:1`. The CPU governor switched from `powersave` to
`performance` between the control snapshots of trial 7. The series held the
machine's shared benchmark lock for all eight trials. The first and last
control snapshots were at 05:46:11 and 06:46:48 UTC+03:00. CPU idle was 84–97%
and I/O wait was 0–1% in the one-second samples before and after each trial.

| Trial | Start (UTC+03:00) | CPU governor | Write (s) | Wall (s) | Pages/s | File (MiB) | Links (MiB) | WAL peak (MiB) | Harness RSS (MiB) | Inlink p95 (ms) | Nonempty reads | Busy |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 A | 05:46:11 | powersave | 394.1 | 439.2 | 50.8 | 1,104.5 | 1,099.3 | 67.8 | 426.4 | 28.46 | 388 | 0 |
| 2 B | 05:53:33 | powersave | 461.4 | 540.7 | 43.3 | 1,035.4 | 1,030.2 | 68.7 | 429.3 | 8.83 | 458 | 0 |
| 3 C | 06:02:37 | powersave | 325.8 | 362.0 | 61.4 | 909.0 | 903.9 | 48.2 | 422.9 | 6.45 | 323 | 0 |
| 4 D | 06:08:42 | powersave | 465.6 | 516.3 | 43.0 | 560.5 | 555.3 | 34.3 | 429.3 | 9.07 | 462 | 0 |
| 5 D | 06:17:21 | powersave | 545.9 | 598.7 | 36.6 | 560.5 | 555.3 | 36.3 | 427.7 | 11.04 | 542 | 0 |
| 6 C | 06:27:23 | powersave | 339.8 | 374.8 | 58.9 | 909.0 | 903.9 | 47.4 | 424.6 | 11.36 | 337 | 0 |
| 7 B | 06:33:41 | powersave → performance | 366.9 | 404.1 | 54.5 | 1,035.4 | 1,030.2 | 70.3 | 421.3 | 3.84 | 364 | 0 |
| 8 A | 06:40:28 | performance | 338.3 | 378.6 | 59.1 | 1,104.5 | 1,099.3 | 120.3 | 426.6 | 18.76 | 333 | 0 |

Each trial committed 19,980 Pages and 9,310,680 Links. All 20 failures per
trial returned `SQLITE_CONSTRAINT_PRIMARYKEY` and left no partial rows.
`integrity_check` returned `ok` and `foreign_key_check` found zero violations
in every file. The four successive 5,000-Page rates in trial order were:

| Trial | Pages/s in each 5,000-Page window |
|---|---|
| 1 A | 58.5 / 50.8 / 46.1 / 49.2 |
| 2 B | 64.7 / 47.7 / 39.8 / 32.5 |
| 3 C | 73.2 / 65.5 / 63.1 / 49.0 |
| 4 D | 52.5 / 43.1 / 44.3 / 35.4 |
| 5 D | 50.0 / 45.7 / 31.4 / 28.2 |
| 6 C | 54.6 / 62.9 / 66.7 / 53.3 |
| 7 B | 61.8 / 59.3 / 53.8 / 45.9 |
| 8 A | 71.2 / 63.2 / 56.2 / 50.0 |

**Choice: C.** Its pooled rate was 60.10 Pages/s. A and B reached 54.62 and
48.29, below the tie cutoff of 57.09. Relative to C, D saved 38.56% of Link
bytes and its higher p95 was 11.04 ms. Its pooled rate was 39.55 Pages/s,
34.20% below C, outside the 10% allowance. New Crawl files therefore declare
`links` as `WITHOUT ROWID` with one secondary index on `(target_url_id, type)`.
That index supports an inlink read by target, with an optional type filter, and
the target ranges of the post-Crawl inlink count. [Schema](schema.md#table-links)

The decision also selects C using only trials whose two snapshots showed
`powersave`. On that subset, A and B reached 50.75 and 43.35 Pages/s. The
two C trials and two D trials are the same in both calculations.

The recorded series used base `c0162dc30e128b4f86ed0c3b87c727633e7b7ee8`
and the local `layout-series.patch` with SHA-256
`e3fbabc67defa8b07d1f3a94097943e6cf05f62080ef9132c157443d812300a0`.
The original eight JSON reports, `protocol-before.md`, and the load snapshots
in `layout-series.log` were retained beside the scratch files.

## Writer capacity

`scripts/writer_throughput.py` measures Store capacity with the declared
`urls` and `links` tables, using layout C for new Crawl files. It prepares each
Page's 466 Links to 367 targets, seeds the Crawl file and flushes the seed
transaction, and lets the reader complete one round before starting the timer.
During the timed phase each `CrawlWriter.submit()` unit upserts the Page's
discovered URLs, reads back their ids, updates the Page's URL row, and builds
and inserts its Link rows. Every 997th unit then attempts a duplicate Link
primary key. The reader runs in another process and queries inlinks, URL
states, the most linked targets, and a Page's outlinks. The write timer stops
after the final flush. Wall time includes preparation, teardown and checks.

Run the check on a quiet machine. It emits JSON and exits nonzero on a failure.
`--pages` sets a shorter smoke run. [Crawl Store](crawl-store.md)

```bash
scratch=${OPENLINX_BENCH_DIR:-.cache/writer-capacity}
mkdir -p "$scratch"
uv run --locked python scripts/writer_throughput.py --pages 20000 \
  --work-dir "$scratch" > "$scratch/writer20k.json"
```

The floor is 12 Pages/s at 20,000 attempted Pages, a WAL peak of at most
300 MiB and a harness process RSS peak of at most 400 MiB. The concurrent
reader and atomicity checks must also pass.

### Capacity fixture equivalence, 2026-12-10

The layout comparison retained the original prepared fixture. Its harness
RSS included about 255 MiB of resident SQLite file mappings in one `/proc`
sample during B, out of 428 MiB total. For the capacity check, the fixture
shares discovery metadata across URLs, stores its target indexes in 16 bits
when they fit, and bounds the seed statement's parameter list. In a separate
20,000-Page preparation-only check, the increase in process RSS was 35.9 MiB
with the original fixture and 11.5 MiB with the compact fixture. The timed
capacity metric still includes the whole harness process.

Two 105-Page smoke runs on C deliberately failed Page 53. Both stored 104
Pages, 48,464 Links and 2,457 URLs, with zero partial rows and foreign-key
violations and integrity `ok`. The two fixtures produced the same SHA-256
for Link rows ordered by source and ordinal
(`4763fa1462cfb5dcfaa25ec5546d624c095a83a2f32b55fbce6e99b494020cd4`),
and for URLs ordered by id, covering the address, host, flags, origin, depth,
discovery type, `found_on_url_id` and fetch state
(`7c20524c9c539ff5c55ab740619d17ba8910f2a310eb7cacc90f8a34f5f02a83`).

### Capacity run on C, 2026-12-10

The separate run passed all three capacity limits. It used SQLite 3.54.1 and
Python 3.14.10 on the Ryzen 5 5500U and WD PC SN530 NVMe described above, with
Linux 7.3.6-17-omarchy, Btrfs `compress=zstd:1` and the `performance` CPU
governor. The exclusive slot ran from 15:43:16 to 15:49:33 UTC+03:00. The
start and finish samples showed 87% and 90% CPU idle, and 1% and 0% I/O wait.

| Measure | Value |
|---|---:|
| Attempted Pages | 20,000 |
| Write time / total wall time | 342.683 s / 375.376 s |
| Attempted Pages/s (floor 12) | 58.4 |
| Committed Pages/s | 58.3 |
| Pages/s by 5,000-attempt window | 67.2 / 56.4 / 58.3 / 53.3 |
| Committed Links/s | 27,170 |
| Database file / allocated filesystem bytes | 944,214,016 B / 944,214,016 B |
| WAL peak (limit 300 MiB) | 142.7 MiB |
| Harness process RSS peak (limit 400 MiB) | 285.0 MiB |
| Reader / busy / exit code | 1,032 / 0 / 0 |
| Inlink p95 / nonempty samples | 5.32 ms / 256 |
| Committed Pages / Links | 19,980 / 9,310,680 |
| Expected / observed primary-key failures | 20 / 20 |
| Rows left by failed units / foreign-key violations | 0 / 0 |
| SQLite integrity check | `ok` |

Phase order: seed and flush the URLs, complete the reader's first round, then
time the Writer through the final flush. The log records the write and wall
durations. The reader cycles through targets from the first shared template,
and the RSS peak covers the harness process with the Writer thread and input
fixture. The reader process has its own address space.

The measured source snapshot is tree `064c95435d286f8e986e2794b93d4eb4c8ad54dc`,
reconstructed from base `c0162dc30e128b4f86ed0c3b87c727633e7b7ee8` and
`writer20k.patch` (SHA-256
`ff0fb9a96c19bd3944e41e87b068df508a84779a9efc08cd8a031e5bfbe0a650`).
The probe exercises the `urls` and `links` writes, including rollback and
replay within the batch. The
[HTTP qualification](#v01-full-pipeline-http-qualification) exercises the
later inlink-count pass.

### Smoke run, 2026-10-11

A 5,000-Page run (`--pages 5000`) that proves the script. It is not a run against the floor.

- **The machine:**
  - Intel Core i5-12450H (4 performance cores with SMT plus 4 efficiency cores, 12 threads), 16 GB of RAM, WD PC SN740 NVMe SSD
  - Windows 11 Home Single Language 10.0.26200
  - Python 3.14.7 (uv-managed) with SQLite 3.53.1
- **The numbers:**

| Measure | Value |
|---|---|
| Pages | 5,000 in 292.9 s |
| Pages/s | 17.1 |
| Link rows/s | 7,947 |
| WAL peak | 76.9 MiB |
| RSS peak | 148.7 MiB |
| Reader | 760 reads, 0 busy |
| Atomicity | ok: 5 of 5 failing units failed and left 0 rows; 4,995 Pages and 2,327,670 Link rows stored |

## SQLite and HTML storage experiments

These SQLite trials submit 466 Links per Page through the Writer on
[layout C](#links-layout) without a live reader. The
[10,000-Page HTTP benchmark](#http-crawl-with-10000-seeded-page-urls) covers
fetching and extraction as well as Store writes.

### SQLite page size and WAL without a reader

The page-size comparison uses four fresh 10,000-Page files in 4, 16, 16, 4 KiB
order. The WAL probe uses a fresh 4 KiB file and 100,000 attempted Pages.
The rate counts all attempts, including the deliberate primary-key errors.
Before seeding, the harness sets and verifies the requested SQLite page
size, then restores WAL. The Writer
opens the file with its usual options. The harness samples WAL length and its
process RSS every 200 ms while it submits and flushes the Page units. RSS
includes the prepared synthetic workload in the same process. Wall time also
includes preparation, verification and cleanup. The final WAL length is taken
after closing the Writer and before verification. Future runs with
`--no-reader` or `--sqlite-page-size` require WAL mode and a positive WAL
sample, with one final sample before the Writer closes. An explicit page
size must also match the final SQLite PRAGMA. The throughput, RSS and WAL
limits under [Writer capacity](#writer-capacity) apply to the separately
measured 20k run with its concurrent reader.

### SQLite results, 2026-12-11

The host ran Linux x86-64 on a Ryzen 5 5500U (6 cores, 12 threads), with
14.9 GiB of RAM, Python 3.14.10 and SQLite 3.54.1. The files were on a WDC
PC SN530 NVMe drive with Btrfs and `compress=zstd:1`. The measurement slot
ran from 19:05:49 to 20:19:05 UTC+03:00. Snapshots at each trial boundary
record host load, free disk space and the CPU 0 governor. The governor
changed during 10k-2.

The measurement stand is tree `58a42ddbd2340015bac410eeb7a48ea660208e7f`
based on commit `5dcddddbc7c47582ca9dcc0ab65e6b82f4452ef6`. Its only patch
adds the experiment's options in `scripts/writer_throughput.py`, with SHA-256
`4d9c57881aa0386817161f6626fab3150c5a774e8fd0be9475d1ca4af8655723` for the
Git diff and `afd556d292cf8824d106706202c33c76391f97ddb9455756380280128a8b8106`
for the measured script. The schema and Link statements match the
[Writer capacity](#writer-capacity) stand.

| Probe | Start (UTC+03:00) | Governor at boundaries | SQLite page (KiB) | Write (s) | Wall (s) | Pages/s | File (B) | WAL peak (B) | WAL after close (B) | Harness RSS (MiB) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10k-1 | 19:05:52 | performance | 4 | 141.33 | 152.15 | 70.8 | 472,883,200 | 44,121,112 | 0 | 391.7 |
| 10k-2 | 19:08:27 | performance to powersave | 16 | 226.43 | 248.44 | 44.2 | 477,184,000 | 49,781,904 | 0 | 316.7 |
| 10k-3 | 19:12:38 | powersave | 16 | 263.53 | 292.05 | 37.9 | 477,184,000 | 49,798,312 | 0 | 307.9 |
| 10k-4 | 19:17:34 | powersave | 4 | 281.09 | 297.45 | 35.6 | 472,883,200 | 31,110,152 | 0 | 392.3 |
| 100k | 19:22:34 | powersave | 4 | 2990.74 | 3386.72 | 33.4 | 4,875,894,784 | 37,133,592 | 0 | 506.8 |

Each 10k-Page file has 9,990 fetched Pages and 4,655,340 Links after ten
intentional primary-key errors. Integrity was `ok`, with zero foreign-key
violations and no partial rows. The smallest measured write times were
141.33 s for 4 KiB and 226.43 s for 16 KiB, across different CPU profiles.
With `powersave` at both boundaries, the 16 KiB probe took 263.53 s and the
4 KiB probe took 281.09 s. The order by write time depends on which runs are
paired. The 16 KiB files used 4,300,800 additional bytes in both pairs, and
both 16 KiB trials had a larger WAL peak and lower harness RSS. The 4 KiB
probes provide the release baseline for these Store experiments.

The 100k trial stored 99,900 fetched Pages and 46,553,400 Links after 100
intentional primary-key errors. It left zero partial rows and zero foreign-key
violations, with `integrity_check` returning `ok`. The 4,875,894,784 B file
used 4,875,890,688 allocated bytes according to `stat`. Allocated bytes
matched file length in all four 10k trials. The observed 100k rate includes
two short overlaps with local checks, from 19:35:20 to 19:36:09 (focused
tests) and 19:36:20 to 19:37:30 (static checks), UTC+03:00.

```bash
root=${OPENLINX_BENCH_DIR:-.cache/writer-sqlite}
mkdir -p "$root"
probe=0
for page_size in 4096 16384 16384 4096; do
  probe=$((probe + 1))
  uv run --locked python scripts/writer_throughput.py --pages 10000 \
    --sqlite-page-size "$page_size" --no-reader --work-dir "$root" \
    > "$root/sqlite-10k-$probe.json" || exit
done
uv run --locked python scripts/writer_throughput.py --pages 100000 \
  --sqlite-page-size 4096 --no-reader --work-dir "$root" \
  > "$root/sqlite-100k.json"
```

### Zstandard dictionary for HTML

Render the D6 synthetic HTML locally, with no HTTP requests and no faults.
The generator and its fixture dependencies come from commit
`dfde00e4886df0ce3ed056ad9fb3f02c24bca855`, including generator blob
`f4427348466add452aa3782a26a8b2b73db8c5e4`. The 256 training Pages and 1,024
held-out Pages use disjoint ordinals from one deterministic permutation. Each
held-out Page is compressed into its own level-3 frame. The total includes the
16 KiB dictionary once, and every frame is checked against its original HTML.
RSS is the process high-water mark to that point in the run. The experiment
estimates the effect on raw payload bytes for a single templated site. HTML storage is scheduled for v0.2.

### Zstandard results, 2026-12-11

Zstandard 1.6.0 compressed 50,944,125 B of held-out HTML. The 16,384 B
training dictionary reduced the total by 799,678 B (28.05%), including its
own bytes. Training took 307.0 ms. Both dictionary trials took about 2.4× as
long to compress as the plain trials. All 4,096 frame round trips reproduced
the original bytes. Total wall time was 1.408 s, with a harness RSS high-water
mark of 104.4 MiB. The first snapshot at 19:05:49 UTC+03:00 recorded the
performance governor.

| Trial | Dictionary | Frames (B) | Total (B) | Compress (ms) | Decompress (ms) | RSS high-water (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | No | 2,850,922 | 2,850,922 | 50.87 | 21.92 | 104.4 |
| 2 | Yes | 2,034,860 | 2,051,244 | 121.63 | 17.57 | 104.4 |
| 3 | Yes | 2,034,860 | 2,051,244 | 120.27 | 17.21 | 104.4 |
| 4 | No | 2,850,922 | 2,850,922 | 49.45 | 20.31 | 104.4 |

SHA-256 of the length-prefixed training HTML is
`2e84b635a82b624c1b4343852b0c2fa8de4754cb5be07408e697fd7bf61cd1f5`.
The held-out HTML digest is
`9903896c1588b977a0d9e2d3d3f7fc90f78c0b803099a8f64e0a0570d58c2943`,
and the dictionary digest is
`4cab5f37f006fc9b5d3014bdb8e5f03a236939820b55d52716772977f55926c3`.

Run the reproduction on Linux with Python 3.14.

```bash
scratch=${OPENLINX_HTML_BENCH_DIR:-.cache/html-fixture}
mkdir -p "$scratch"
git archive dfde00e4886df0ce3ed056ad9fb3f02c24bca855 -- \
  tests/__init__.py tests/fixture_site/__init__.py \
  tests/fixture_site/routes.py tests/fixture_site/synthetic | tar -xf - -C "$scratch"
cat > "$scratch/measure_dictionary.py" <<'PY'
"""Compare standalone frames on held-out HTML from the D6 synthetic site."""

import argparse
import hashlib
import json
import resource
from compression import zstd
from time import perf_counter

from tests.fixture_site.synthetic.site import SyntheticSite

parser = argparse.ArgumentParser()
parser.add_argument("--train", type=int, default=256)
parser.add_argument("--held-out", type=int, default=1024)
args = parser.parse_args()
if args.train <= 0 or args.held_out <= 0 or args.train + args.held_out > 10_000:
    parser.error("sample counts must be positive and sum to at most 10,000")
started = perf_counter()
site = SyntheticSite(seed=42, pages=10_000, shares={})
samples = [site.render(index * 7919 % 10_000) for index in range(args.train + args.held_out)]
training = samples[: args.train]
held_out = samples[args.train :]


def digest(documents):
    checksum = hashlib.sha256()
    for document in documents:
        checksum.update(len(document).to_bytes(8, "big"))
        checksum.update(document)
    return checksum.hexdigest()


before = perf_counter()
dictionary = zstd.train_dict(training, 16_384)
training_seconds = perf_counter() - before
trials = []
for chosen in (None, dictionary, dictionary, None):
    before = perf_counter()
    frames = [zstd.compress(body, level=3, zstd_dict=chosen) for body in held_out]
    compression_seconds = perf_counter() - before
    before = perf_counter()
    for body, frame in zip(held_out, frames, strict=True):
        if zstd.decompress(frame, zstd_dict=chosen) != body:
            raise RuntimeError("the compressed frame does not reproduce the original HTML")
    decompression_seconds = perf_counter() - before
    frame_bytes = sum(map(len, frames))
    trials.append(
        {
            "dictionary": chosen is not None,
            "frame_bytes": frame_bytes,
            "total_bytes": frame_bytes + (len(dictionary.dict_content) if chosen else 0),
            "compression_seconds": compression_seconds,
            "decompression_seconds": decompression_seconds,
            "peak_rss_kib_so_far": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
    )
    del frames

report = {
    "zstd": zstd.zstd_version,
    "training_samples": len(training),
    "training_sha256": digest(training),
    "training_seconds": training_seconds,
    "held_out_samples": len(held_out),
    "held_out_bytes": sum(map(len, held_out)),
    "held_out_sha256": digest(held_out),
    "dictionary_bytes": len(dictionary.dict_content),
    "dictionary_sha256": hashlib.sha256(dictionary.dict_content).hexdigest(),
    "trials": trials,
    "wall_seconds": perf_counter() - started,
    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
}
print(json.dumps(report, indent=2))
PY
uv run --locked python "$scratch/measure_dictionary.py" > "$scratch/zstd.json"
```

## HTTP Crawl with 10,000 seeded Page URLs

`python -m scripts.crawl_500k` uses `linx crawl --in-process` and measures
Page preparation CPU time in the Crawl process. The `scripts.crawl_pool_cli`
harness runs ordinary `linx crawl` and samples RSS and CPU time of the
observed child processes.

The 026 release fixture uses seed 42, fanout 50 and zero added latency, with
no concurrent Store reader. The `nested_divs` and `ends_worker` faults are
disabled. The fixture discovers 10,000 Page URLs including the Seed, 1,872
HTTP 200 resources, 100 distinct HTTP 404 URLs and 203 URLs skipped by Link
type. Both Crawls account for all 12,175 URLs and 11,992 HTTP attempts excluding
robots.txt. The 10 Page URLs returning HTTP 500 each take three attempts and
produce no Page row. The other 9,990 Page URLs return HTTP 200 and are parsed.

The host was an AMD Ryzen 5 5500U with six physical cores, 12 logical CPUs,
16 GB RAM, Btrfs, Python 3.14.10 and SQLite 3.54.1. The in-process Crawl ran
on Linux `7.3.6-11-omarchy` and the default pool on `7.3.6-17-omarchy`.
Both measurement trees use [Links layout A](#links-layout), the rowid
table with primary key `(source_url_id, ordinal)` and secondary indexes
on `(target_url_id)` and `(type, target_url_id)`.

| Run | Crawl time (s) | Parsed Pages | Links | Crawl RSS Q2 / Q4 / growth (bytes) | Peak WAL (bytes) | Closed Store (bytes) |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| In-process, 10 Dec 2026 | 681.05 | 9,990 | 3,976,427 | 199,868,416 / 232,296,448 / 32,428,032 | 23,422,232 | 481,185,792 |
| Default CLI, four workers, 11 Dec 2026 | 580.31 | 9,990 | 3,976,427 | 206,082,048 / 262,356,992 / 56,274,944 | 26,211,472 | 480,591,872 |

Crawl-process RSS growth is the Q4 peak less the Q2 peak. The allowance is the
larger of 64 MiB (67,108,864 bytes) and 10% of the Q2 peak. Both runs pass.
The default CLI reports four workers. All four were observed simultaneously in
separate spawn processes and exited along with the guardian and resource
tracker. Its summed process-tree RSS peaks in Q2 and Q4 were 478,879,744 and
535,244,800 bytes, a rise of 56,365,056 bytes. Summed RSS can count shared
pages in more than one process.

Both Crawls completed with a closed WAL of zero bytes, `integrity_check = ok`
and zero foreign key violations. The compared URL outcomes, stable Page
fields, Inlinks, Rules, Affected URLs and Health match. The full digest of
3,976,427 Link rows is the same in both runs after normalizing the fixture port
and comparing URL identities and stable fields. Its SHA-256 is
`0de4706f0d6e7eafddc31464728a773ed87d157856acebcfb15250e13319fbbc`.

The in-process measurement tree was `3e0975109477242d790be561797deb92629b8239`.
It ran on mains power in `performance` with an in-process preparation CPU
counter. The ordinary `linx crawl` subprocess ran on battery in `power-saver`
on `0c10284d6563c94621ab59b4227270853e1712f2`. Short checks started before
handoff and overlapped the first 44 seconds after the HTTP launcher started.
These elapsed times describe separate conditions. A speed comparison requires
a matched control.

A separate SQL replay on a saved Store measured the Inlinks update at 16.62 s
with its scoped mmap limit, up from 8.06 s. The paired HTTP results cover the
release fixture, in-process baseline and default pool rerun. Evaluation of the
URL-to-ID cache and Link extractor variants is pending. The 500,000-URL
in-process and pool Crawls and the worker-count comparison follow v0.1.

### Excluded D6 trials, 2026-12-12

The completed trials used the same seeded HTTP fixture, four default workers and
[Links layout A](#links-layout). A is the default CLI tree
`0c10284d6563c94621ab59b4227270853e1712f2`. B uses a bounded Writer
URL-to-ID cache on `49147537f9a353f937d8a404ba76ef80a14ae880`. C uses
early Link extractor branches and `gc=False` for `DiscoveredLink` on
`e3d50d80a69e7a29e91622656b7f3ba10b3f45cb`.
The host ran Linux `7.3.6-17-omarchy` in `performance` on mains power
with CPU affinity 0–11 for the completed trials.

| Series start (UTC+03:00) | Trial | Crawl time (s) | Verification |
| --- | --- | ---: | --- |
| 15:43:02 | 01-A | 274.73 | Passed |
| 15:43:02 | 02-B | 271.75 | Passed |
| 15:43:02 | 03-C | 271.56 | Passed |
| 15:43:02 | 04-C | 274.69 | Passed |
| 15:43:02 | 05-B | — | Interrupted by reboot |
| 15:43:02 | 06-A | — | Unstarted |
| 19:16:11 | 01-A | — | Interrupted by reboot |
| 19:35:57 | 01-A | — | `linx init` exited on SIGSEGV |
| 19:35:57 | 02-B | — | Stopped after 01-A failed |
| 19:40:19 | 01-A | 271.40 | Passed |
| 19:40:19 | 02-B | 263.92 | Passed |
| 19:40:19 | 03-C | 264.97 | Passed |
| 19:40:19 | 04-C | 268.28 | Passed |
| 19:40:19 | 05-B | 263.50 | Passed |
| 19:40:19 | 06-A | — | Interrupted by reboot |

Every completed trial matched the fixture counts and full Link digest above
and passed the Crawl RSS and Store integrity checks. The series are excluded
from the D6 speed comparison. A complete interleaved series requires both
control trials in the same boot. The final control's Summary and Rule SQL
readings are pending.

## v0.1 full-pipeline HTTP qualification

The run started on 2026-12-11T14:56:07+03:00. The pinned Git tree was
`31053ee26b9990ebf8a2c146b08cde8d77bcbec0`, with layout C, integrated Status and Skill,
and the atomic inlink pass. The Links table used WITHOUT ROWID and
the `links_target_type` index on `(target_url_id, type)`. This separate
qualification measures the integrated pipeline with layout C and live
readers.

- **Host** — AMD Ryzen 5 5500U with Radeon Graphics, 6 physical cores and
  12 logical CPUs, 14.95 GiB RAM.
  Linux-7.3.6-17-omarchy-x86_64-with-glibc2.44, Python 3.14.10, SQLite 3.54.1 and CPU governor `powersave`.
- **Fixture** — 026's seeded HTTP workload with 10,000 requested Pages, seed 42,
  fanout 50 and no added latency. A separate `linx crawl --detach` process
  ran the full pipeline. Four native parse workers were observed together.
  The external reader used separate CLI processes for `issues` and `page`.

| Measure | Result |
|---|---|
| Crawl wall time | 435.87 s (22.94 requested Pages/s) |
| Page rows | 9,990 |
| Unique recorded URLs | 12,175 |
| Link rows | 3,976,427 |
| Injected HTTP 500 outcomes | 10 |
| WAL peak / final | 18.24 MiB / 0 B |
| Crawl process-tree RSS peak | 440.79 MiB |
| Store integrity / foreign key errors | ok / 0 |
| Response headers / SQLite file | 2,129,920 B of 397,234,176 B (0.5362%) |

Response header bytes are the `dbstat` pages owned by `response_headers`,
including its indexes, divided by the completed SQLite file size.
The verifier checked each URL against the fixture, including
1,872 Resources, 100 missing URLs
and 203 unfollowed URLs.
Each of the ten HTTP 500 URLs took three attempts and stored no Page.
The completed Crawl had no stop reason.

| Process RSS | Q2 peak | Q4 peak | Growth | Allowance |
|---|---|---|---|---|
| Detached Crawl process | 195.36 MiB | 197.96 MiB | 2.61 MiB | 64.00 MiB |
| Whole Crawl process tree | 438.31 MiB | 440.79 MiB | 2.48 MiB | 64.00 MiB |

The 026 owner RSS bound is the larger of 64 MiB or 10% of the Q2 peak.
It passed. The process-tree series is recorded as an observation. No parse
worker remained after shutdown.

| Live reader | Elapsed | Stored Pages at entry / exit | WAL bytes at entry / exit | Result |
|---|---|---|---|---|
| `linx issues` | 1.270 s | 3,362 / 3,393 | 13,797,912 / 13,797,912 | 10 Issues, complete first window |
| `linx page` | 0.878 s | 3,454 / 3,454 | 13,797,912 / 13,797,912 | one stored Page with 5 Issues |

Independent Status subprocesses and read-only Store probes both reported
`running` before and after each reader. The detached Crawl later completed.
The reader snapshots can affect SQLite checkpoint timing and the observed WAL.

An independent read-only scan checked `inlinks`, `unique_inlinks` and
`linking_pages_pct` against saved Links on all 9,990 Pages. It found zero
mismatches. The status-200 denominator was 9,990.

After the Crawl timer and RSS sampling, with zero WAL, one public
`linx summary` took 1.615 s and counted 1,872 Resources.
One read-only SQLite execution of the recorded `image-missing-alt-text`
Rule SQL took 0.491 s and matched its materialized count of 0.
SQLite had no `sqlite_stat` tables. The `mmap_size` was 0 B and the page
size was 4096 B. The observation ran no `ANALYZE`.
These read timings are reported separately from the acceptance limits.

## TLS handshake

`scripts/tls_handshake_speed.py` compares the two trust store paths of the crawler's TLS setup ([crawling.md](crawling.md#tls)): truststore, which asks the operating system, and certifi's bundle.

- **What it does:** for each of five public hosts (www.python.org, github.com, www.wikipedia.org, www.cloudflare.com, pypi.org) it connects once to find an address that answers, then times 20 fresh TLS handshakes per trust store, alternating them, certificate verification included. A host that does not answer is named and skipped.
- **Running it:** `uv run python scripts/tls_handshake_speed.py`. `--rounds` and a list of host names change the run. It prints the median and 90th percentile handshake per host and over all hosts.
- **The result:** the hosted measurements below show extra handshake time with truststore. The accepted policy retains the operating-system trust store as the default and certifi only when truststore cannot be loaded. Task 6.4's measurement and policy acceptance criteria are met under revised D5, with the observed overhead accepted.

### Runs, 2026-10-27

- **The machine:** the machine of the writer's smoke run above, on a home network connection. Linux is WSL2 (kernel 6.18) on the same machine.
- **The numbers:** the median handshake over the hosts that answered.

| OS | Python | Hosts | truststore | certifi | Difference |
|---|---|---|---|---|---|
| Windows 11 | 3.14.7 | 4 | 80.7 ms | 80.0 ms | +0.7 ms |
| Windows 11 | 3.14.7 | 5 | 75.5 ms | 74.6 ms | +0.9 ms |
| Linux (WSL2) | 3.13.18 | 3 | 72.3 ms | 70.1 ms | +2.2 ms |
| Linux (WSL2) | 3.13.18 | 5 | 71.9 ms | 73.5 ms | -1.6 ms |

Per host the difference ran from -4.5 to +6.0 ms, both ways, inside the network's own spread. Building the context takes 2 to 6 ms with truststore and 24 to 28 ms with certifi, once per run.

### Hosted runs, 2026-11-04

[Proof PR #40](https://github.com/openlinx/openlinx/pull/40) supplied the one-off TLS
workflow and was closed unmerged after the measurements and its separate
[nine-cell correctness CI](https://github.com/openlinx/openlinx/actions/runs/41816962565)
passed. [Run 41816962562](https://github.com/openlinx/openlinx/actions/runs/41816962562),
attempt 1, completed successfully on all three OSes. The measured checkout was
`232845ede757d4b3a9f46c152809b2a6b5a05478`, based on 022 checkpoint
`50cbcf6ff453c6c52487d9ddc5c07e97b5f4ca18`. The PR base was main
`82ffcce61f4e3fc800726e8690eedbc4d55b08af`; the event's synthetic merge SHA
`d5f1fd43d11d839fee02c830fff60caccfbcdf6b` was not the measured checkout.

The command was `uv run --locked python scripts/tls_handshake_speed.py --rounds 20`.
Each OS completed all five hosts, with 20 handshakes per host per store: 100 per
store and 200 per OS. No host was skipped and no measurement error was logged.
All three jobs used truststore 0.10.5, certifi 2026.10.23 and Actions runner 2.338.2.
The job's `Set up job` log records the image version and software manifest.

| OS | Architecture | Python | OpenSSL | Runner image | Image version | Job log |
|---|---|---|---|---|---|---|
| Windows Server 2025, 10.0.26100 | AMD64 | 3.14.10 | 3.5.9 | windows-2025-vs2026 | 20261030.294.1 | [Windows](https://github.com/openlinx/openlinx/actions/runs/41816962562/job/126530027421) |
| Ubuntu 26.04.1, kernel 7.0.0-1017-azure, glibc 2.43 | x86_64 | 3.14.4 | 3.5.5 | ubuntu-26.04 | 20261025.179.1 | [Linux](https://github.com/openlinx/openlinx/actions/runs/41816962562/job/126530027560) |
| macOS 26.6.2, build 25G83 | arm64 | 3.14.10 | 4.1.0 | macos-26-arm64 | 20261026.0455.2 | [macOS](https://github.com/openlinx/openlinx/actions/runs/41816962562/job/126530161212) |

The script and lock SHA256 values matched across all three jobs:

- `scripts/tls_handshake_speed.py`: `5bb693046f9868aee267b3f9c20ea9157a6719c6475b660fd26352fcca47a630`
- `uv.lock`: `12dc153f22a43a4bf5c86398e8a2da4a7b6c13be783f2af6daef97bfd5d0c678`

Context construction was measured once per store, separately from handshakes:

| OS | truststore | certifi |
|---|---|---|
| Windows | 83.4 ms | 58.7 ms |
| Linux | 1.9 ms | 7.9 ms |
| macOS | 20.8 ms | 38.9 ms |

The following cells are median / p90 handshake milliseconds, including certificate
verification and excluding TCP connection setup. Difference is the reported
truststore median minus certifi median, calculated before display rounding.
Each pooled row combines the 100 samples per store from that OS's five hosts.

#### Windows

| Host | truststore median / p90 | certifi median / p90 | Difference |
|---|---|---|---|
| www.python.org | 4.6 / 5.8 | 3.5 / 4.1 | +1.1 ms |
| github.com | 20.8 / 28.2 | 18.6 / 22.6 | +2.2 ms |
| www.wikipedia.org | 21.2 / 25.2 | 19.7 / 23.9 | +1.5 ms |
| www.cloudflare.com | 8.9 / 10.8 | 7.7 / 9.2 | +1.2 ms |
| pypi.org | 4.6 / 5.7 | 3.4 / 4.0 | +1.2 ms |
| All hosts | 8.9 / 25.0 | 7.7 / 22.4 | +1.3 ms |

#### Linux

| Host | truststore median / p90 | certifi median / p90 | Difference |
|---|---|---|---|
| www.python.org | 8.8 / 9.7 | 3.6 / 4.4 | +5.2 ms |
| github.com | 60.4 / 61.4 | 51.8 / 55.4 | +8.6 ms |
| www.wikipedia.org | 25.3 / 25.9 | 19.8 / 20.2 | +5.6 ms |
| www.cloudflare.com | 18.1 / 19.0 | 12.4 / 13.0 | +5.7 ms |
| pypi.org | 15.6 / 16.2 | 10.1 / 10.4 | +5.5 ms |
| All hosts | 18.1 / 60.4 | 12.4 / 51.8 | +5.7 ms |

#### macOS

| Host | truststore median / p90 | certifi median / p90 | Difference |
|---|---|---|---|
| www.python.org | 16.2 / 25.2 | 6.3 / 11.4 | +9.8 ms |
| github.com | 26.7 / 34.4 | 19.4 / 24.6 | +7.3 ms |
| www.wikipedia.org | 17.0 / 23.2 | 6.7 / 10.9 | +10.3 ms |
| www.cloudflare.com | 14.7 / 22.9 | 6.4 / 11.3 | +8.3 ms |
| pypi.org | 14.0 / 17.5 | 5.6 / 9.6 | +8.3 ms |
| All hosts | 16.2 / 27.1 | 6.8 / 19.5 | +9.4 ms |

All 15 host median differences were positive. On Linux and macOS, every truststore
median exceeded the corresponding certifi p90; Windows distributions overlapped
more. This is an observed difference, not a statistical significance test. The
2026-10-27 manual Windows/WSL results remain evidence for their dated environments;
they do not establish a general absence of overhead on the hosted environments.

These are single runs per OS, with truststore always first in each alternating
pair. The report contains aggregates, not raw samples, so it cannot separate an
order effect or establish repeatability. Compare the stores within each OS; pooled
absolute timings across different networks, OSes and OpenSSL versions are not
comparable evidence of a store's cost. No selective rerun or significance threshold
was used to accept these measurements.

The measurements and the TLS policy reconciliation are accepted. Revised D5
retains the fetching spec's operating-system trust requirement and accepts the
observed overhead, satisfying task 6.4's measurement and policy acceptance criteria.
Public-host timings do not establish
equivalent trust policies. The runtime default remains truststore, with certifi
only when truststore cannot be loaded.
