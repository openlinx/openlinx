# Historical Crawl fixtures

## Pre-Health Rules preview Crawl files

`preview-wal.sqlite.gz` and `preview-delete.sqlite.gz` are compressed SQLite files from
`18fa7640d3a2a9754d0f55af3b97bd4f2399a0ad`. In a temporary Workspace, run that
producer's `linx init`, set `[store] journal_mode` to `wal` or `delete` and
`[rules.title-too-long] max_chars = 70`, then run
`linx crawl http://127.0.0.1:<port> --max-urls 1 --concurrency 1`.
The root HTML is `<title>Index</title><a href="/guide?p=1">Guide</a>`.
Compress the stopped Crawl after the CLI closes the file and checkpoints WAL.

The [Continue tests](../test_preview_continue.py) unpack each copy as
`preview.sqlite` and select it by path. Setup changes only the loopback port
in `seeds.url` and `urls.url` for the local fixture server. The DDL and both
Rule snapshots come from the producer, including the three exact placeholder
queries. The refusal cases then alter a copy to check that Continue rejects
an unrecognised preview before writing.

## HTTP evidence in OpenLinx 0.1.0rc1

The [RC1 tests](../test_http_evidence_rc1.py) use two real Crawls from
`openlinx-0.1.0rc1-py3-none-any.whl` on Linux with Python 3.14.10.
The wheel's SHA-256 is
`51a4aa5fd2839964bc76064dd480dc4b9c38d9880b1f750b7e8d107f2342057e`.
Keep the schema, all 42 Rule rows, recorded settings and results from that
producer. Running the current checkout would replace the SQL under test.

| Archive | URL limit | Crawl State | Internal Pages | Affected Pages | Health Score |
|---|---:|---|---:|---:|---:|
| `rc1-four.sqlite.gz` | 50 | completed | 4 | 3 | 25 |
| `rc1-pending.sqlite.gz` | 3 | stopped by `max_urls` | 3 | 3 | 0 |

### Reproduce the two Crawls

Verify the wheel with `sha256sum` and install it in a separate virtual
environment. Save the following as `produce.py` in an empty temporary
directory outside the checkout. From there run
`python produce.py /absolute/path/to/rc1/bin/linx`. This uses a fresh
Workspace per Crawl and a single loopback origin. Concurrency 1 leaves
`/c-cached` queued with zero attempts in the stopped Crawl.

```python
import gzip
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

root = (
    b'<p>blank</p><a href="/a-empty">Open</a><a href="/b-part">Open</a><a href="/c-cached">Open</a>'
)
routes = {
    "/robots.txt": (200, b"User-agent: *\nAllow: /\n", {}),
    "/": (200, root, {}),
    "/a-empty": (204, b"", {}),
    "/b-part": (206, b"<html><head><!--ABCDEFGHIJK", {"Content-Range": "bytes 0-26/1362"}),
    "/c-cached": (304, b"", {"Location": "/wrong"}),
}


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        status, body, headers = routes[self.path]
        self.send_response(status)
        mime = "text/plain" if self.path == "/robots.txt" else "text/html"
        self.send_header("Content-Type", mime)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
Thread(target=server.serve_forever, daemon=True).start()
origin = f"http://127.0.0.1:{server.server_port}"
env = {"HOME": str(Path.cwd()), "NO_PROXY": "127.0.0.1", "PYTHONDONTWRITEBYTECODE": "1"}
for name, limit in [("four", "50"), ("pending", "3")]:
    work = Path(name).resolve()
    work.mkdir()
    subprocess.run([sys.argv[1], "init"], cwd=work, env=env, check=True)
    subprocess.run(
        [
            sys.argv[1],
            "crawl",
            origin + "/",
            "--in-process",
            "--concurrency",
            "1",
            "--max-urls",
            limit,
            "--network-wait",
            "0",
            "--no-check-external",
            "--retries",
            "0",
        ],
        cwd=work,
        env=env,
        check=True,
    )
    [source] = (work / ".openlinx" / "crawls").glob("*.sqlite")
    wal = Path(str(source) + "-wal")
    assert not wal.exists() or wal.stat().st_size == 0
    file = shutil.copyfile(source, Path(f"rc1-{name}.sqlite"))
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("SELECT origin FROM origins").fetchall() == [(origin,)]
        assert db.execute("SELECT DISTINCT host FROM urls").fetchall() == [("127.0.0.1",)]
        with db:
            db.execute(
                "UPDATE crawl SET cwd='/fixture', settings_file='/fixture/openlinx.toml', "
                "platform='Linux'"
            )
        db.execute("VACUUM")
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    data = file.read_bytes()
    assert str(work).encode() not in data
    Path(f"{file}.gz").write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
server.shutdown()
server.server_close()
```

### Verify the copies

Compare each copy to its closed producer file. Check all tables and the
schema. Only `crawl.cwd`, `crawl.settings_file` and `crawl.platform` should
differ. Inspect text fields including both argument lists, Scope, settings,
URLs and headers for local paths, credentials and hosts other than
`127.0.0.1`. The `http://*` pattern in the recorded Rule SQL is a glob.
Only the two `.sqlite.gz` files belong here. The port, Crawl ids, timestamps
and timings can change on each run.

The saved `title-missing` query returns `/`, `/a-empty` and `/b-part` in
both files. In the completed Crawl, `/c-cached` has HTTP 304 and
`indexability_status` equal to `redirected`. Use
[`copy_rc1(file, "pending")`](../rc1.py) for each Resume test and rebind
the loopback port on that private copy before making requests.
