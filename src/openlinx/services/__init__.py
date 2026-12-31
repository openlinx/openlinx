"""Implement Workspace, Crawl, Query and Report operations beneath the Command adapters.

control: StopRequest, request_stop.
crawl_diff: CrawlDiff, CrawlDiffRequest, crawl_diff.
crawl_planning: SitemapFiles.
crawling: CrawlOverrides, CrawlRequest, KEEP, continue_crawl, plan_crawl, start_crawl.
detach: RESUME_LOCKED_EXIT, DetachedChild, detach_new_crawl, detach_resume, read_handover,
verify_reservation.
doctor: run_doctor.
hooks: default_hooks, in_process_page_executor.
preflight: preview_crawl.
query: AFFECTED_URL_FIELDS, DEFAULT_SUMMARY_TOP, HTTP_RECHECKS, ISSUES, ISSUE_FIELDS,
MAX_SUMMARY_TOP, PAGE_FIELDS, PAGES, QueryRequest, RECHECK_FIELDS, SOURCE_FIELDS, SUMMARY_TOP_HINT,
http_rechecks, issue_detail, issue_list, page, pages, sql_query, summary.
rules: RulesRequest, default_rule_items, rule_item, rule_items.
run_lifecycle: validate_detached_resume.
schema: SchemaDescription, describe_schema.
schema_doc: render_tables.
settings: default_tables.
skill: InstallRequest, install_skill.
status: eta_is_lower_bound, eta_seconds, show_status.
workspace: InitRequest, init_workspace.
"""
