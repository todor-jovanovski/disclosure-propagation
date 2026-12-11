from pathlib import Path

import duckdb
import pytest

from disprop.api.publish import (
    SERVING_TABLES,
    SERVING_VERSION,
    InputChangedError,
    ServingTable,
    publish,
)
from disprop.tables import Tables
from tests import serving_store


@pytest.fixture
def tables(tmp_path: Path) -> Tables:
    return serving_store.build(tmp_path / "tables")


def test_publish_writes_every_serving_table_with_its_run_manifest(
    tables: Tables, tmp_path: Path
) -> None:
    target = tmp_path / "serving" / "disprop.duckdb"
    published = publish(tables, target)

    assert published.path == target
    assert not target.with_name("disprop.duckdb.tmp").exists()
    with duckdb.connect(str(target), read_only=True) as con:
        names = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
        assert set(published.rows) | {"run", "inputs"} == names
        assert con.execute("SELECT serving_version FROM run").fetchall() == [(SERVING_VERSION,)]
        inputs = dict(con.execute("SELECT dataset, digest FROM inputs").fetchall())
    assert inputs == {dataset: tables.digest(dataset) for dataset in inputs}
    assert "universe" in inputs


def test_officer_changes_wait_for_their_classification(tables: Tables, tmp_path: Path) -> None:
    target = tmp_path / "disprop.duckdb"
    publish(tables, target)

    with duckdb.connect(str(target), read_only=True) as con:
        accessions = {
            row[0] for row in con.execute("SELECT accession FROM event_disclosures").fetchall()
        }
    assert serving_store.BETA_EXIT_COSTS in accessions
    assert serving_store.BETA_OFFICER_CHANGE not in accessions


def test_only_names_are_published_as_names(tables: Tables, tmp_path: Path) -> None:
    target = tmp_path / "disprop.duckdb"
    publish(tables, target)

    with duckdb.connect(str(target), read_only=True) as con:
        names = {row[0] for row in con.execute("SELECT name FROM names").fetchall()}
    assert names == {"Alpha Corp", "Old Beta Inc", "Beta Inc", "Gamma Holdings"}


def test_a_failed_publish_keeps_the_previous_file(tables: Tables, tmp_path: Path) -> None:
    target = tmp_path / "disprop.duckdb"
    publish(tables, target)
    before = target.read_bytes()
    broken = ServingTable("broken", ("sessions",), "SELECT missing_column FROM {sessions}")

    with pytest.raises(duckdb.BinderException):
        publish(tables, target, [broken])

    assert target.read_bytes() == before
    assert not target.with_name("disprop.duckdb.tmp").exists()


class RewrittenWhileRead(Tables):
    """A store whose tables the pipeline rewrites just as publishing reads them."""

    def glob(self, dataset: str) -> str:
        self.write(dataset, "all", self.read(dataset).head(3), fingerprint="later")
        return super().glob(dataset)


def test_an_input_rewritten_while_publishing_fails_the_run(tables: Tables, tmp_path: Path) -> None:
    target = tmp_path / "disprop.duckdb"

    with pytest.raises(InputChangedError, match="sessions"):
        publish(RewrittenWhileRead(tables.root), target, SERVING_TABLES[:1])

    assert not target.exists()
