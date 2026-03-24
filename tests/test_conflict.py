"""Tests for LWW conflict resolution."""

from p2pcalc.conflict import ConflictResolver


def test_first_write_always_applies():
    r = ConflictResolver()
    assert r.should_apply("A1", 1000.0, "peer_a") is True


def test_higher_timestamp_wins():
    r = ConflictResolver()
    r.record("A1", 1000.0, "peer_a")
    assert r.should_apply("A1", 1001.0, "peer_b") is True
    assert r.should_apply("A1", 999.0, "peer_c") is False


def test_equal_timestamp_lexicographic_tiebreak():
    r = ConflictResolver()
    r.record("A1", 1000.0, "peer_a")
    # "peer_b" > "peer_a" lexicographically -> wins
    assert r.should_apply("A1", 1000.0, "peer_b") is True
    # "peer_a" == "peer_a" -> not greater -> loses
    assert r.should_apply("A1", 1000.0, "peer_a") is False


def test_structural_ops_always_apply():
    r = ConflictResolver()
    # Empty cell_ref means structural op
    assert r.should_apply("", 500.0, "peer_x") is True
    r.record("A1", 2000.0, "peer_y")
    assert r.should_apply("", 100.0, "peer_z") is True


def test_record_and_get_meta():
    r = ConflictResolver()
    r.record("A1", 1000.0, "peer_a")
    meta = r.get_meta("A1")
    assert meta is not None
    assert meta.timestamp == 1000.0
    assert meta.peer_id == "peer_a"


def test_record_updates_existing():
    r = ConflictResolver()
    r.record("A1", 1000.0, "peer_a")
    r.record("A1", 2000.0, "peer_b")
    meta = r.get_meta("A1")
    assert meta.timestamp == 2000.0
    assert meta.peer_id == "peer_b"


def test_load_from_rows():
    r = ConflictResolver()
    rows = [
        ("A1", 1000.0, "peer_a"),
        ("B2", 2000.0, "peer_b"),
    ]
    r.load_from_rows(rows)
    assert r.get_meta("A1").peer_id == "peer_a"
    assert r.get_meta("B2").timestamp == 2000.0


def test_different_cells_independent():
    r = ConflictResolver()
    r.record("A1", 1000.0, "peer_a")
    # B2 has no prior metadata, so any write applies
    assert r.should_apply("B2", 500.0, "peer_c") is True
