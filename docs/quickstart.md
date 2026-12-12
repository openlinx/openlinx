# Find a missing title with OpenLinx

This exercise uses two local Pages. You will follow one Link, identify a
missing title and inspect the affected Page. The web server only listens on
`127.0.0.1`. Use a shell where requests to that address stay on your machine.

## Get the CLI

For the unpublished candidate, start in a checkout that contains version
`0.1.0rc1`. With [uv](https://docs.astral.sh/uv/) installed, run

```sh
uv sync --locked
uv run --locked linx --version
```

Activate the environment in the terminal you will use for OpenLinx.
On Linux or macOS run `. .venv/bin/activate`. In Windows PowerShell run
`.\.venv\Scripts\Activate.ps1`. After publication you can use the
[standalone installation](../README.md#install) and skip activation.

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
served site and the checkout. This keeps settings and Crawl files private.

```sh
linx init
linx crawl http://127.0.0.1:8000/ --max-urls 10
linx summary --top 3
```

`init` creates `openlinx.toml` and `.openlinx/` in this Workspace. Save
the `crawl_id` from the Crawl result. In the Summary, check that
`crawl.state` is `completed` and `totals.pages` is `2`. A request for
`/robots.txt` returning 404 is expected on this site.

## Trace one Issue to its Page

```sh
linx issues --fields rule_id,priority,affected_count --limit 10
linx issues title-missing --fields address --limit 10
linx pages --fields address,title_1 --limit 10
```

Several Rules can fire on these short Pages. Find `title-missing` in the
first result. Its `affected_count` is 1. The second Command identifies
`/sale.html`. The third lets you compare the two titles.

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

Run `linx page http://127.0.0.1:8000/sale.html`. The Page returned HTTP
200 and has an H1. Its HTML still needs a descriptive `<title>`. Add
`<title>Seasonal sale</title>` before the H1 in `sale.html`, then run a
new Crawl in the same Workspace.

```sh
linx crawl http://127.0.0.1:8000/ --max-urls 10
linx pages --fields address,title_1 --limit 10
linx issues --fields rule_id,affected_count --limit 10
```

Check the new title and confirm `title-missing` has disappeared. To inspect
the original result, add `--crawl` followed by the first Crawl ID to
`linx pages`. Stop the local web server with Ctrl+C in its terminal.

## Try a site you control

Choose a Seed you have permission to crawl. Review the [Scope and External URL
settings](crawling.md) first. Keep an explicit [URL request budget](crawling.md#the-url-limit).
The default Crawl is uncapped. Retries and robots.txt requests can add HTTP
traffic beyond that budget. If the result is `stopped` with reason `max_urls`,
report partial coverage. Agree on a larger budget before using [Resume](crawl-control.md#resume-a-crawl).

See the [Command reference](cli.md#audit-command-reference) for JSON examples,
[Skill guide](skill.md) for running a Quick check with an agent and
[troubleshooting](troubleshooting.md) for first-run problems.
