# Find a missing title with OpenLinx

This exercise uses two local Pages. You will follow one Link, identify a
missing title and inspect the affected Page. The web server only listens on
`127.0.0.1`. Use a shell where requests to that address stay on your machine.

## Get the CLI

[Install the CLI from GitHub](../README.md#install) and check that
`linx --version` prints `OpenLinx 0.1.0rc1`. If you installed the GitHub
archive, [upgrade it first](installation.md#switch-from-the-github-archive)
even if the version matches. You can then
[start the local site](#start-a-local-site) without activating an environment.

To run the CLI from a checkout instead, start in the
repository root. With [uv](https://docs.astral.sh/uv/) installed, run

```sh
uv sync --locked
uv run --locked linx --version
```

Activate the environment in the terminal you will use for OpenLinx.
On Linux or macOS run `. .venv/bin/activate`. In Windows PowerShell run
`.\.venv\Scripts\Activate.ps1`.

Run `linx --version`. For this candidate, expect `OpenLinx 0.1.0rc1`.
If a different version runs, check [which executable your shell found](troubleshooting.md).

## Start a local site

In a second terminal with Python 3, create a **new, empty** directory
outside your checkout. In it, create two files with these contents.

**`index.html`**

```html
<title>Shop</title><h1>Shop</h1><a href="/sale.html">Sale</a>
```

**`sale.html`**

```html
<h1>Sale</h1>
```

Serve only this directory. Use `python3` or `py` if that is how you start Python.

```sh
python -m http.server 8000 --bind 127.0.0.1
```

Leave this terminal running. If port 8000 is busy, choose a free port and
replace 8000 throughout the example.

## Run the Crawl

In the terminal with `linx`, go to a different empty directory outside the
served site and the checkout. This keeps settings and Crawl files out of
the web server's directory.

```sh
linx init
linx crawl http://127.0.0.1:8000/ --max-urls 10
```

`init` creates `openlinx.toml` and `.openlinx/` in this Workspace. Save
the `crawl_id` from the Crawl result and use it in place of `CRAWL_ID`
throughout this example. The `crawl_file` field gives the full path to
the SQLite file. This example creates `127.0.0.1-<id>.sqlite` under
`.openlinx/crawls/`.

```sh
linx summary --crawl CRAWL_ID --top 3
```

In the Summary, check that `crawl.state` is `completed` and `totals.pages`
is `2`. A request for `/robots.txt` returning 404 is expected on this site.

If you use an [agent with the Skill](skill.md), you can ask it to read the
same result from this Workspace.

> Show me the Summary and the Issues found in Crawl `CRAWL_ID`.

## Trace one Issue to its Page

```sh
linx issues --crawl CRAWL_ID --fields rule_id,priority,affected_count --limit 10
```

Several Rules can fire on these short Pages. Find `title-missing` in the
list. Its `affected_count` is 1. Read the Rule, find the Affected URL and
inspect that Page.

```sh
linx rules show title-missing
linx issues title-missing --crawl CRAWL_ID --fields address --limit 10
linx page http://127.0.0.1:8000/sale.html --crawl CRAWL_ID
```

The Rule catches both missing and empty titles. For `/sale.html`,
`columns.status_code` is `200` and `columns.h1_1` is `"Sale"`, but
`columns.title_1` is `null`. Compare the two Pages.

```sh
linx pages --crawl CRAWL_ID --fields address,title_1 --limit 10
```

```json
{
  "total": 2,
  "items": [
    {"address": "http://127.0.0.1:8000/", "title_1": "Shop"},
    {"address": "http://127.0.0.1:8000/sale.html", "title_1": null}
  ],
  "next_cursor": null
}
```

Add `<title>Seasonal sale</title>` before the H1 in `sale.html`, then run a
new Crawl in the same Workspace.

```sh
linx crawl http://127.0.0.1:8000/ --max-urls 10
```

Use the `crawl_id` of the new Crawl in place of `NEW_CRAWL_ID`.

```sh
linx pages --crawl NEW_CRAWL_ID --fields address,title_1 --limit 10
linx issues title-missing --crawl NEW_CRAWL_ID --fields address --limit 10
```

Check the new title and confirm that `total` for `title-missing` is now `0`.
Use the first Crawl's ID to inspect the original result. Stop the local web server
with Ctrl+C in its terminal.

## Find the Link with the server offline

Which Page linked to the sale, and what did the Link say? Leave the server
off. Save this [read-only query](querying.md#read-only-sql) as `links.sql`
in the Workspace. Use the same port as in the original Crawl.

```sql
SELECT source.url, link.anchor_text
FROM links AS link
JOIN urls AS source ON source.id = link.source_url_id
JOIN urls AS target ON target.id = link.target_url_id
WHERE link.type = 'hyperlink'
  AND target.url = 'http://127.0.0.1:8000/sale.html'
```

Use the first Crawl's ID. The query reads the saved SQLite file.

```sh
linx sql --crawl CRAWL_ID --file links.sql
```

The `rows` array contains one row, `["http://127.0.0.1:8000/", "Sale"]`.
You can trace the Link back to the home Page even after changing the site.

## Try a site you control

Choose a Seed you have permission to crawl. Review the [Scope and External URL
settings](crawling.md) first. Keep an explicit [URL request budget](crawling.md#the-url-limit).
The default Crawl is uncapped. Retries, robots.txt requests and network probes can
add HTTP traffic beyond that budget. If the result is `stopped` with reason `max_urls`,
report partial coverage. Agree on a larger budget before using [Resume](crawl-control.md#resume-a-crawl).

See the [Command reference](cli.md#audit-command-reference) for JSON examples,
[Skill guide](skill.md) for running a Quick check with an agent and
[troubleshooting](troubleshooting.md) for first-run problems.
