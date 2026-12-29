from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import polars as pl
import pytest

from staqkit import AccessError, DataStore
from staqkit.project import Project
from staqkit.runtime import Filters


@pytest.fixture
def store(tmp_path: Path) -> Iterator[DataStore]:
    schemas = tmp_path / "config/table_schemas"
    keys = tmp_path / "config/keys"
    source = tmp_path / "stages/source"
    stage = tmp_path / "stages/read"
    output = tmp_path / "data/stages/source"
    for directory in (schemas, keys, source, stage, output):
        directory.mkdir(parents=True)
    (schemas / "groups.yaml").write_text(
        "role: keys\nddl: |\n  CREATE TABLE groups (gid BIGINT PRIMARY KEY)\n"
    )
    (keys / "visible.yaml").write_text("table: groups\nrows: [{gid: 0}]\n")
    (keys / "hidden.yaml").write_text("table: groups\nrows: [{gid: 1}]\n")
    (schemas / "t.yaml").write_text(
        "ddl: |\n  CREATE TABLE t (id BIGINT PRIMARY KEY, g VARCHAR, "
        "gid BIGINT REFERENCES groups(gid))\n"
    )
    (source / "stage.yaml").write_text(
        "inputs: {}\nparams: {}\nouts:\n  rows: {path: t.parquet, table: t}\n"
    )
    (stage / "stage.yaml").write_text(
        "inputs:\n  tables: [{stage: source, out: rows}]\n"
        "  keys: [config/keys/visible.yaml]\nparams: {}\n"
    )
    pl.DataFrame(
        {"id": [1, 2, 3, 4], "g": ["a", None, "b", "a"], "gid": [0, None, 0, 1]}
    ).write_parquet(output / "t.parquet")

    project = Project.load(tmp_path)
    with closing(DataStore(project, project.plans["read"])) as data_store:
        yield data_store


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"g": ["a", None]}, [1, 2]),
        ({"g": [None]}, [2]),
        ({"g": (None, "b")}, [2, 3]),
        ({"g": ["a", None], "id": 2}, [2]),
        ({"g": None}, [2]),
        ({"g": ["b"]}, [3]),
        ({"g": []}, []),
        ({"gid": [0, None]}, [1, 2, 3]),
    ],
)
def test_query_nullable_columns(
    store: DataStore, filters: Filters, expected: list[int]
) -> None:
    assert store.query("t", filters)["id"].sort().to_list() == expected


def test_query_rejects_hidden_key_alongside_null(store: DataStore) -> None:
    with pytest.raises(AccessError):
        store.query("t", {"gid": [1, None]})
