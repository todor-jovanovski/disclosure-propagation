import fcntl
import threading
from datetime import datetime
from pathlib import Path

import duckdb
import pytest

from disprop.api.publish import (
    MODEL_TABLES,
    SERVING_TABLES,
    SERVING_VERSION,
    InputChangedError,
    ServingTable,
    publish,
)
from disprop.api.serving import Serving, View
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


def test_model_tables_publish_empty_with_their_steps_schemas_until_their_run(
    tmp_path: Path,
) -> None:
    tables = serving_store.build(tmp_path / "tables", model_tables=False)
    target = tmp_path / "disprop.duckdb"

    published = publish(tables, target)

    with duckdb.connect(str(target), read_only=True) as con:
        partitions = dict(con.execute("SELECT dataset, partitions FROM inputs").fetchall())
        columns = {row[0] for row in con.execute("DESCRIBE statements").fetchall()}
    assert {dataset: partitions[dataset] for dataset in MODEL_TABLES} == dict.fromkeys(
        MODEL_TABLES, 0
    )
    assert published.rows["link_evidence"] == published.rows["statements"] == 0
    assert {"quote", "masked_quote", "names", "novelty_known_at"} <= columns
    assert published.rows["event_disclosures"] == 18


def test_classified_disclosures_join_the_events(tables: Tables, tmp_path: Path) -> None:
    target = tmp_path / "disprop.duckdb"
    publish(tables, target)

    with duckdb.connect(str(target), read_only=True) as con:
        forms = dict(con.execute("SELECT accession, form FROM event_disclosures").fetchall())
    assert forms[serving_store.GAMMA_SIX_K] == "6-K"
    assert serving_store.BETA_OFFICER_CHANGE not in forms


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


def published_at(view: View) -> datetime:
    return view.rows("SELECT published_at FROM run", {})[0][0]


def test_a_republished_database_replaces_the_one_open_once_its_views_are_done(
    tables: Tables, tmp_path: Path
) -> None:
    target = tmp_path / "serving" / "disprop.duckdb"
    publish(tables, target)
    serving = Serving(target)
    reading = serving.view()
    first = published_at(reading)

    publish(tables, target)
    later: list[datetime] = []
    waiting = threading.Thread(target=lambda: later.append(published_at(serving.view())))
    waiting.start()
    waiting.join(timeout=0.3)

    # The new view waits for the one still reading the replaced file, which reads on.
    assert waiting.is_alive()
    assert published_at(reading) == first
    reading.close()
    waiting.join(timeout=5)
    assert later and later[0] > first


def test_a_publish_waits_for_one_already_publishing_the_target(
    tables: Tables, tmp_path: Path
) -> None:
    target = tmp_path / "disprop.duckdb"
    publishing = threading.Thread(target=lambda: publish(tables, target, SERVING_TABLES[:1]))

    with target.with_name("disprop.duckdb.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        publishing.start()
        publishing.join(timeout=1)
        assert publishing.is_alive()
        assert not target.exists()

    publishing.join(timeout=30)
    assert target.exists()
