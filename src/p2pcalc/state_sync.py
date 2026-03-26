"""Late-joiner state sync protocol for P2PCalc.

Responder: fetches snapshot from local EtherCalc + last 200 ops from DB.
Requester: applies snapshot to local EtherCalc, replays op_log_tail.
"""

from __future__ import annotations

import logging

import httpx

from .messages import OperationMessage
from .persistence import PersistenceStore
from .conflict import ConflictResolver

logger = logging.getLogger("p2pcalc")


async def build_sync_response(
    sheet_id: str,
    ethercalc_base: str,
    store: PersistenceStore,
) -> dict:
    """Build a STATE_RESPONSE payload for a requesting peer."""
    snapshot = ""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            resp = await client.get(f"{ethercalc_base}/_/{sheet_id}")
            if resp.status_code == 200:
                snapshot = resp.text
    except Exception as e:
        logger.error(f"Failed to fetch snapshot from EtherCalc: {e}")

    recent_ops = store.get_recent_ops(sheet_id, limit=200)

    return {
        "type": "STATE_RESPONSE",
        "sheet_id": sheet_id,
        "snapshot": snapshot,
        "op_log_tail": recent_ops,
    }


async def apply_sync_response(
    response: dict,
    ethercalc_base: str,
    store: PersistenceStore,
    resolver: ConflictResolver,
) -> None:
    """Apply a STATE_RESPONSE received from a remote peer."""
    sheet_id = response.get("sheet_id", "default")
    snapshot = response.get("snapshot", "")
    op_log_tail = response.get("op_log_tail", [])

    # Step 1: PUT snapshot to local EtherCalc
    if snapshot:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
                await client.put(
                    f"{ethercalc_base}/_/{sheet_id}",
                    content=snapshot,
                    headers={"Content-Type": "text/x-socialcalc"},
                )
            logger.info(f"Applied snapshot for sheet '{sheet_id}'")
            store.save_snapshot(sheet_id, snapshot)
        except Exception as e:
            logger.error(f"Failed to apply snapshot: {e}")

    # Step 2: Replay op_log_tail in timestamp order
    sorted_ops = sorted(op_log_tail, key=lambda o: o["timestamp"])
    applied = 0
    for op_dict in sorted_ops:
        op = OperationMessage.from_dict(
            {
                "op_id": op_dict["op_id"],
                "peer_id": op_dict["peer_id"],
                "timestamp": op_dict["timestamp"],
                "sheet_id": sheet_id,
                "command": op_dict["command"],
                "cell_ref": op_dict.get("cell_ref", ""),
                "msg_type": "OPERATION",
            }
        )

        if store.has_op(op.op_id):
            continue

        cell_ref = op.cell_ref
        if resolver.should_apply(cell_ref, op.timestamp, op.peer_id):
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
                    await client.post(
                        f"{ethercalc_base}/_/{sheet_id}",
                        json={"command": op.command},
                    )
                resolver.record(cell_ref, op.timestamp, op.peer_id)
                store.save_op(op)
                if cell_ref:
                    store.save_cell_meta(sheet_id, cell_ref, op.timestamp, op.peer_id)
                applied += 1
            except Exception as e:
                logger.error(f"Failed to replay op {op.op_id}: {e}")

    logger.info(f"Replayed {applied} ops from sync response")
