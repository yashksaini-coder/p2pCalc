"""SQLite persistence: snapshots, op_log, cell_meta tables."""

from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path

from .messages import OperationMessage

logger = logging.getLogger("p2pcalc")


class PersistenceStore:
    """SQLite-backed storage for P2PCalc state."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._create_tables()

    def _create_tables(self) -> None:
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS snapshots (
                sheet_id    TEXT PRIMARY KEY,
                data        TEXT NOT NULL,
                timestamp   REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS op_log (
                op_id       TEXT PRIMARY KEY,
                sheet_id    TEXT NOT NULL,
                peer_id     TEXT NOT NULL,
                timestamp   REAL NOT NULL,
                command     TEXT NOT NULL,
                cell_ref    TEXT NOT NULL DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_op_sheet_ts
                ON op_log(sheet_id, timestamp);

            CREATE TABLE IF NOT EXISTS cell_meta (
                sheet_id    TEXT NOT NULL,
                cell_ref    TEXT NOT NULL,
                timestamp   REAL NOT NULL,
                peer_id     TEXT NOT NULL,
                PRIMARY KEY (sheet_id, cell_ref)
            );
        """)
        self.conn.commit()

    # --- Snapshots ---

    def save_snapshot(self, sheet_id: str, data: str) -> None:
        now = time.time()
        self.conn.execute(
            """INSERT INTO snapshots (sheet_id, data, timestamp)
               VALUES (?, ?, ?)
               ON CONFLICT(sheet_id) DO UPDATE SET
                   data = excluded.data,
                   timestamp = excluded.timestamp""",
            (sheet_id, data, now),
        )
        self.conn.commit()

    def load_snapshot(self, sheet_id: str) -> tuple[str, float] | None:
        """Returns (data, timestamp) or None."""
        row = self.conn.execute(
            "SELECT data, timestamp FROM snapshots WHERE sheet_id = ?",
            (sheet_id,),
        ).fetchone()
        return row

    # --- Op Log ---

    def save_op(self, op: OperationMessage) -> None:
        self.conn.execute(
            """INSERT OR IGNORE INTO op_log
               (op_id, sheet_id, peer_id, timestamp, command, cell_ref)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                op.op_id,
                op.sheet_id,
                op.peer_id,
                op.timestamp,
                op.command,
                op.cell_ref,
            ),
        )
        self.conn.commit()

    def get_recent_ops(self, sheet_id: str, limit: int = 200) -> list[dict]:
        rows = self.conn.execute(
            """SELECT op_id, peer_id, timestamp, command, cell_ref
               FROM op_log WHERE sheet_id = ?
               ORDER BY timestamp DESC LIMIT ?""",
            (sheet_id, limit),
        ).fetchall()
        return [
            {
                "op_id": r[0],
                "peer_id": r[1],
                "timestamp": r[2],
                "command": r[3],
                "cell_ref": r[4],
            }
            for r in rows
        ]

    def get_op_count(self, sheet_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM op_log WHERE sheet_id = ?",
            (sheet_id,),
        ).fetchone()
        return row[0] if row else 0

    def has_op(self, op_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM op_log WHERE op_id = ?",
            (op_id,),
        ).fetchone()
        return row is not None

    # --- Cell Meta ---

    def save_cell_meta(
        self, sheet_id: str, cell_ref: str, timestamp: float, peer_id: str
    ) -> None:
        self.conn.execute(
            """INSERT INTO cell_meta (sheet_id, cell_ref, timestamp, peer_id)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(sheet_id, cell_ref) DO UPDATE SET
                   timestamp = excluded.timestamp,
                   peer_id = excluded.peer_id
               WHERE excluded.timestamp > cell_meta.timestamp
                  OR (excluded.timestamp = cell_meta.timestamp
                      AND excluded.peer_id > cell_meta.peer_id)""",
            (sheet_id, cell_ref, timestamp, peer_id),
        )
        self.conn.commit()

    def load_cell_meta(self, sheet_id: str) -> list[tuple[str, float, str]]:
        """Returns list of (cell_ref, timestamp, peer_id)."""
        rows = self.conn.execute(
            "SELECT cell_ref, timestamp, peer_id FROM cell_meta WHERE sheet_id = ?",
            (sheet_id,),
        ).fetchall()
        return rows

    def close(self) -> None:
        self.conn.close()
