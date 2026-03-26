"""Tests for SQLite persistence layer."""

import os
import tempfile

from p2pcalc.persistence import PersistenceStore
from p2pcalc.messages import OperationMessage


def make_store() -> PersistenceStore:
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return PersistenceStore(tmp)


def test_snapshot_save_load():
    store = make_store()
    store.save_snapshot("sheet1", '{"cells": {"A1": 42}}')
    result = store.load_snapshot("sheet1")
    assert result is not None
    data, ts = result
    assert '"A1"' in data
    assert ts > 0
    store.close()


def test_snapshot_overwrite():
    store = make_store()
    store.save_snapshot("sheet1", "v1")
    store.save_snapshot("sheet1", "v2")
    data, _ = store.load_snapshot("sheet1")
    assert data == "v2"
    store.close()


def test_snapshot_missing():
    store = make_store()
    assert store.load_snapshot("nonexistent") is None
    store.close()


def test_op_save_and_count():
    store = make_store()
    op = OperationMessage.create("peer1", "sheet1", "set A1 value n 1")
    store.save_op(op)
    assert store.get_op_count("sheet1") == 1
    store.close()


def test_op_dedup():
    store = make_store()
    op = OperationMessage.create("peer1", "sheet1", "set A1 value n 1")
    store.save_op(op)
    store.save_op(op)  # duplicate
    assert store.get_op_count("sheet1") == 1
    store.close()


def test_has_op():
    store = make_store()
    op = OperationMessage.create("peer1", "sheet1", "set A1 value n 1")
    assert store.has_op(op.op_id) is False
    store.save_op(op)
    assert store.has_op(op.op_id) is True
    store.close()


def test_recent_ops_ordering():
    store = make_store()
    for i in range(5):
        op = OperationMessage.create("peer1", "sheet1", f"set A{i + 1} value n {i}")
        store.save_op(op)

    recent = store.get_recent_ops("sheet1", limit=3)
    assert len(recent) == 3
    # DESC ordering — most recent first
    assert recent[0]["timestamp"] >= recent[1]["timestamp"]
    store.close()


def test_cell_meta_save_load():
    store = make_store()
    store.save_cell_meta("sheet1", "A1", 1000.0, "peer_a")
    store.save_cell_meta("sheet1", "B2", 2000.0, "peer_b")
    rows = store.load_cell_meta("sheet1")
    assert len(rows) == 2
    refs = {r[0] for r in rows}
    assert "A1" in refs
    assert "B2" in refs
    store.close()


def test_cell_meta_upsert():
    store = make_store()
    store.save_cell_meta("sheet1", "A1", 1000.0, "peer_a")
    store.save_cell_meta("sheet1", "A1", 2000.0, "peer_b")
    rows = store.load_cell_meta("sheet1")
    assert len(rows) == 1
    assert rows[0][1] == 2000.0  # timestamp
    assert rows[0][2] == "peer_b"  # peer_id
    store.close()
