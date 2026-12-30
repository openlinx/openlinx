# OpenLinx

OpenLinx is an open-source SEO crawler for people and coding agents.
The `linx` CLI saves each Crawl in one local SQLite file with a
[public, versioned schema](https://github.com/openlinx/openlinx/blob/main/docs/schema.md).
You can answer new questions with [read-only SQL](https://github.com/openlinx/openlinx/blob/main/docs/querying.md#read-only-sql)
without sending another request to the site.

In the [two-Page example](https://github.com/openlinx/openlinx/blob/main/docs/quickstart.md),
`linx issues title-missing` flags `/sale.html`. Even after you stop the web server,
you can [run `linx sql`](https://github.com/openlinx/openlinx/blob/main/docs/quickstart.md#find-the-link-with-the-server-offline)
to see that `/` linked to `/sale.html` with the text `Sale`.

OpenLinx runs [42 built-in Rules](https://github.com/openlinx/openlinx/blob/main/docs/rules.md)
by default and saves the SQL you need to reproduce each Issue.
It needs no account, sends no telemetry and never calls an LLM.

Run `linx --help` to explore the CLI or `linx commands` for Commands and options
in JSON. The [OpenLinx Skill](https://github.com/openlinx/openlinx/blob/main/docs/skill.md)
guides Codex and Claude Code through the same CLI.

[Installation](https://github.com/openlinx/openlinx/blob/main/docs/installation.md) ·
[CLI reference](https://github.com/openlinx/openlinx/blob/main/docs/cli.md) ·
[Quick start](https://github.com/openlinx/openlinx/blob/main/docs/quickstart.md#start-a-local-site)
