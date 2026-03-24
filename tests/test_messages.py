"""Tests for OperationMessage serialization and cell_ref extraction."""

from p2pcalc.messages import OperationMessage, extract_cell_ref


def test_create_and_serialize_roundtrip():
    op = OperationMessage.create(
        peer_id="QmTestPeer123",
        sheet_id="demo-sheet",
        command="set A1 value n 42",
    )
    assert op.peer_id == "QmTestPeer123"
    assert op.sheet_id == "demo-sheet"
    assert op.command == "set A1 value n 42"
    assert op.cell_ref == "A1"
    assert op.msg_type == "OPERATION"
    assert op.op_id  # UUID, not empty

    data = op.serialize()
    restored = OperationMessage.deserialize(data)

    assert restored.op_id == op.op_id
    assert restored.peer_id == op.peer_id
    assert restored.timestamp == op.timestamp
    assert restored.sheet_id == op.sheet_id
    assert restored.command == op.command
    assert restored.cell_ref == op.cell_ref
    assert restored.msg_type == op.msg_type


def test_dict_roundtrip():
    op = OperationMessage.create("peer1", "sheet1", "set B2 formula =SUM(A1:A5)")
    d = op.to_dict()
    restored = OperationMessage.from_dict(d)
    assert restored.op_id == op.op_id
    assert restored.cell_ref == "B2"


def test_extract_cell_ref_set_command():
    assert extract_cell_ref("set A1 value n 42") == "A1"
    assert extract_cell_ref("set B2 formula =SUM(A1:A5)") == "B2"
    assert extract_cell_ref("set c3 value t Hello") == "C3"


def test_extract_cell_ref_structural_ops():
    assert extract_cell_ref("insertrow 3") == ""
    assert extract_cell_ref("deletecolumn 2") == ""
    assert extract_cell_ref("") == ""


def test_extract_cell_ref_unknown_command():
    assert extract_cell_ref("copy A1:B5") == ""
    assert extract_cell_ref("paste A1") == ""
