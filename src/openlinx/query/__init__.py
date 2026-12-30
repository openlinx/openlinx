"""Define filter, sort, cursor and result contracts for Crawl queries.

columns: unknown_column.
crawl_diff: Counts, DiffRow, compare, counts, reasons.
diff_groups: Group, GroupCounts, GroupSide, compare_groups.
diff_method: method.
diff_population: verified_groups.
page_cursor: PageAnchor, decode_page_cursor, encode_page_cursor.
sort: SortKey.
sql: DEFAULT_SQL_LIMIT, DEFAULT_SQL_TIMEOUT, MAX_SQL_LIMIT, SQL_LIMIT_HINT, SQL_TIMEOUT_HINT.
summary: ContentTypeCount, CrawlDepth, CrawlInfo, DepthCount, HealthScore,
    Indexability, IndexabilityCount, IssueBucket, IssueSummary, ResponseTime,
    StatusClasses, SummaryModel, TimeBucket, TopIssue, Totals.
where: And, Comparison, Contains, Expression, IsNull, Value, parse.
"""
