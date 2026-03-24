"""OperationMessage dataclass + JSON serialization."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass


@dataclass
class OperationMessage:
    op_id: str
    peer_id: str
    timestamp: float  # Unix seconds (float for sub-ms precision)
    sheet_id: str
    command: str
    cell_ref: str = ""  # e.g. "A1" — extracted from command for conflict resolution
    msg_type: str = "OPERATION"

    @classmethod
    def create(cls, peer_id: str, sheet_id: str, command: str) -> OperationMessage:
        return cls(
            op_id=str(uuid.uuid4()),
            peer_id=peer_id,
            timestamp=time.time(),
            sheet_id=sheet_id,
            command=command,
            cell_ref=extract_cell_ref(command),
        )

    def serialize(self) -> bytes:
        return json.dumps(asdict(self)).encode("utf-8")

    @classmethod
    def deserialize(cls, data: bytes) -> OperationMessage:
        d = json.loads(data.decode("utf-8"))
        return cls(**d)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> OperationMessage:
        return cls(**d)


def extract_cell_ref(command: str) -> str:
    """Extract cell reference from a SocialCalc command string.

    Examples:
        "set A1 value n 42" -> "A1"
        "set B2 formula =SUM(A1:A5)" -> "B2"
        "insertrow 3" -> ""  (structural op, no cell ref)
    """
    parts = command.strip().split()
    if len(parts) >= 2 and parts[0] == "set":
        return parts[1].upper()
    return ""
