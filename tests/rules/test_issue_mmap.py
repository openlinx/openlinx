"""Check that materialising an Issue bounds Writer mmap and leaves commit to the Writer."""

import json

import pytest
from sqlalchemy import Connection, event
from sqlalchemy.exc import IntegrityError

from openlinx.clock import SystemClock
from openlinx.rules.images import IMAGE_MISSING_ALT_TEXT
from openlinx.store.issues import affected_urls_unit
from openlinx.store.writer import CrawlWriter
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.crawling import crawled
from tests.support.crawls import query


@pytest.mark.usefixtures("temp_workspace")
@pytest.mark.parametrize("reject_insert", [False, True], ids=["commit", "rollback"])
def test_issue_materialisation_scopes_writer_mmap(
    fixture_site: StartSite, reject_insert: bool
) -> None:
    server = fixture_site(
        Site(
            {
                "/": Page(
                    body='<img src="/image.png" srcset="/image.png 2x">'
                    '<img src="/image.png" alt=""><img src="/image.png" alt="Logo">'
                ),
                "/image.png": Status(200, body="image", content_type="image/png"),
            }
        )
    )
    file = crawled(server.url("/"))
    literal = {"missing_alt_attribute": 1, "empty_alt": 1}
    previous_finding = {"missing_alt_attribute": 8, "empty_alt": 9}
    used_limits: list[int] = []
    exits: list[tuple[int, bool]] = []
    limit = 16 * 1024 * 1024
    rule_id = IMAGE_MISSING_ALT_TEXT.id

    def finding() -> object:
        [(detail,)] = query(file, "SELECT detail FROM affected_urls WHERE rule_id = ?", (rule_id,))
        return json.loads(detail)

    def read_limit(connection: Connection) -> int:
        current: int = connection.exec_driver_sql("PRAGMA main.mmap_size").scalar_one()
        return current

    def observe_insert(
        connection: Connection, _cursor: object, statement: str, *_details: object
    ) -> None:
        if statement.startswith("INSERT INTO affected_urls"):
            used_limits.append(read_limit(connection))

    def prepare(connection: Connection) -> None:
        connection.exec_driver_sql(f"PRAGMA main.mmap_size = {limit}").close()
        connection.exec_driver_sql(
            "UPDATE affected_urls SET detail = ? WHERE rule_id = ?",
            (json.dumps(previous_finding), rule_id),
        ).close()
        if reject_insert:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_issue BEFORE INSERT ON affected_urls "
                "BEGIN SELECT RAISE(ABORT, 'rejected issue insert'); END"
            ).close()
        event.listen(connection, "before_cursor_execute", observe_insert)

    assert finding() == literal
    unit = affected_urls_unit(IMAGE_MISSING_ALT_TEXT)

    def materialise(connection: Connection) -> None:
        transaction = connection.get_transaction()
        driver = connection.connection.driver_connection
        assert transaction is not None
        assert driver is not None
        assert driver.in_transaction
        try:
            unit(connection)
        finally:
            exits.append(
                (
                    read_limit(connection),
                    connection.get_transaction() is transaction
                    and transaction.is_active
                    and driver.in_transaction,
                )
            )
            # Observe the committed finding before the Writer can commit this batch.
            assert finding() == previous_finding

    with CrawlWriter(file, SystemClock()) as writer:
        writer.run(prepare)
        writer.flush()
        assert writer.run(read_limit) == limit
        if reject_insert:
            with pytest.raises(IntegrityError, match="rejected issue insert"):
                writer.run(materialise)
        else:
            writer.run(materialise)
        writer.flush()

    assert used_limits == [0]
    assert exits == [(limit, True)]
    assert finding() == (previous_finding if reject_insert else literal)
