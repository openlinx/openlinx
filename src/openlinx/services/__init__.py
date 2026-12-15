"""Implement Workspace, Crawl, Query and Report operations beneath the Command adapters.

control: StopRequest, request_stop.
crawling: CrawlOverrides, CrawlRequest, KEEP, continue_crawl, plan_crawl, start_crawl.
detach: DetachedChild, detach_new_crawl, detach_resume, read_handover.
doctor: run_doctor.
hooks: default_hooks, in_process_page_executor.
query: AFFECTED_URL_FIELDS, DEFAULT_SUMMARY_TOP, ISSUES, ISSUE_FIELDS, MAX_SUMMARY_TOP,
PAGE_FIELDS, PAGES, QueryRequest, SUMMARY_TOP_HINT, issue_detail, issue_list, page,
pages, sql_query, summary.
rules: RulesRequest, default_rule_items, rule_item, rule_items.
run_lifecycle: validate_detached_resume.
schema: SchemaDescription, describe_schema.
schema_doc: render_tables.
settings: default_tables.
status: show_status.
workspace: InitRequest, init_workspace.
"""
