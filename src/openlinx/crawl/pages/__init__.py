"""Prepare each response with one parse behind the PageExecutor boundary.

preparation: Extractor, extractor, PageInput, PageSettings, PreparedPage, PageExecutor,
InProcessExecutor, prepare_page, is_html_type, response_links, response_directives.
directives: RobotsDirectives, NO_DIRECTIVES, robots_directives, meta_robots_contents.
decoding: decode_html, query_codec.
links: parse_html, locate_links, LocatedLink.
headers: header_links_with_parameters. refresh: refresh_url, META_REFRESH_SELECTOR.
parse_pool: PoolExecutor, WorkerStartError, default_workers.
"""
