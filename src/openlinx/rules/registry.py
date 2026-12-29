"""Collect the Rules in catalogue order."""

from dataclasses import replace

from openlinx.rules.canonicals import RULES as CANONICAL_RULES
from openlinx.rules.content import RULES as CONTENT_RULES
from openlinx.rules.directives import RULES as DIRECTIVE_RULES
from openlinx.rules.headings import RULES as HEADING_RULES
from openlinx.rules.images import RULES as IMAGE_RULES
from openlinx.rules.meta_descriptions import RULES as META_DESCRIPTION_RULES
from openlinx.rules.model import Rule
from openlinx.rules.response_codes import RULES as RESPONSE_CODE_RULES
from openlinx.rules.security import RULES as SECURITY_RULES
from openlinx.rules.titles import RULES as TITLE_RULES
from openlinx.rules.urls import RULES as URL_RULES
from openlinx.store.records import RecordedQueries

# Follow the spec's order of categories and the order of each category's table.
RULES: tuple[Rule, ...] = (
    *RESPONSE_CODE_RULES,
    *SECURITY_RULES,
    *TITLE_RULES,
    *META_DESCRIPTION_RULES,
    *HEADING_RULES,
    *CANONICAL_RULES,
    *DIRECTIVE_RULES,
    *CONTENT_RULES,
    *URL_RULES,
    *IMAGE_RULES,
)

RC1_RULES = tuple(
    replace(rule, reproduce_sql=rule.rc1_sql) if rule.rc1_sql is not None else rule
    for rule in RULES
)
_RC1_QUERIES = {rule.id: rule.rc1_sql for rule in RULES}


def uses_rc1_queries(recorded: RecordedQueries | None) -> bool:
    """Select one trusted interpretation for the entire snapshot."""
    if recorded is None:
        return False
    saved = dict(recorded.queries)
    if not recorded.preview and saved.keys() != _RC1_QUERIES.keys():
        return False
    for rule_id, sql in saved.items():
        if recorded.preview and rule_id in ("h2-missing", "low-word-count", "url-parameters"):
            continue
        prior = _RC1_QUERIES.get(rule_id)
        if prior is not None and prior != sql:
            return False
    return True


def rules_for(recorded: RecordedQueries | None) -> tuple[Rule, ...]:
    return RC1_RULES if uses_rc1_queries(recorded) else RULES
