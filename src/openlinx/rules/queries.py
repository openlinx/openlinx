"""Build both installed interpretations of Rules that depend on HTTP evidence."""

from typing import TypedDict


class _Queries(TypedDict):
    reproduce_sql: str
    rc1_sql: str


def document_check(condition: str) -> str:
    return f"{condition} This check skips source Pages with HTTP status 204, 205, 206 or 304."


def _document(alias: str) -> str:
    return (
        f"{alias}.parsed = 1\n"
        "  -- No content, a partial response or a 304 cannot establish a whole document.\n"
        f"  AND {alias}.status_code NOT IN (204, 205, 206, 304)"
    )


def http_queries(template: str) -> _Queries:
    """Keep the original SQL byte-for-byte so an older Crawl can be recognised on Resume."""
    return {
        "reproduce_sql": template.format(
            document=_document("urls"), source_document=_document("source_url")
        ),
        "rc1_sql": template.format(
            document="urls.parsed = 1", source_document="source_url.parsed = 1"
        ),
    }
