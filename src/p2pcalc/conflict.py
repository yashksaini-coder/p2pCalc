"""LWW conflict resolution — per-cell timestamp + peer_id tiebreak."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CellMeta:
    cell_ref: str
    timestamp: float
    peer_id: str


class ConflictResolver:
    """Tracks per-cell (timestamp, peer_id) and determines whether an
    incoming operation should be applied (Last-Write-Wins)."""

    def __init__(self):
        self._cells: dict[str, CellMeta] = {}

    def should_apply(
        self, cell_ref: str, incoming_ts: float, incoming_peer: str
    ) -> bool:
        """Return True if the incoming op wins over the current cell state.

        Rules:
        - If no prior metadata for this cell, always apply.
        - Higher timestamp wins.
        - On equal timestamps, lexicographically larger peer_id wins.
        """
        if not cell_ref:
            # Structural ops (insertrow, deletecolumn) — always apply
            return True

        existing = self._cells.get(cell_ref)
        if existing is None:
            return True
        if incoming_ts > existing.timestamp:
            return True
        if incoming_ts == existing.timestamp:
            return incoming_peer > existing.peer_id
        return False

    def record(self, cell_ref: str, timestamp: float, peer_id: str) -> None:
        """Record that a cell was updated at a given time by a given peer."""
        if not cell_ref:
            return
        self._cells[cell_ref] = CellMeta(
            cell_ref=cell_ref,
            timestamp=timestamp,
            peer_id=peer_id,
        )

    def get_meta(self, cell_ref: str) -> CellMeta | None:
        return self._cells.get(cell_ref)

    def get_all_meta(self) -> dict[str, CellMeta]:
        return dict(self._cells)

    def load_from_rows(self, rows: list[tuple[str, float, str]]) -> None:
        """Load cell metadata from DB rows: (cell_ref, timestamp, peer_id)."""
        for cell_ref, ts, pid in rows:
            self._cells[cell_ref] = CellMeta(cell_ref, ts, pid)
