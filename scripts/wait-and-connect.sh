#!/usr/bin/env bash
# Wait for peer-1 adapter to be ready, discover its peer ID, then start with --connect.
# Usage: wait-and-connect.sh <peer1-host> <peer1-libp2p-port> [extra p2pcalc args...]

set -euo pipefail

PEER1_HOST="${1:?peer1 host required}"
PEER1_PORT="${2:?peer1 libp2p port required}"
shift 2

PEER1_ADAPTER="http://${PEER1_HOST}:8001"

echo "Waiting for peer-1 adapter at ${PEER1_ADAPTER} ..."
until curl -sf "${PEER1_ADAPTER}/" >/dev/null 2>&1; do
  sleep 1
done

# Give peer-1 a moment to fully initialize libp2p
sleep 2

CONNECT_ADDR="/dns4/${PEER1_HOST}/tcp/${PEER1_PORT}/ws/p2p/$(curl -sf "${PEER1_ADAPTER}/_p2pcalc/peer-id" 2>/dev/null || echo "")"

# If we couldn't get peer ID via API, start without --connect
if [[ "$CONNECT_ADDR" == *"/p2p/" ]]; then
  echo "Could not discover peer-1 ID, starting without --connect"
  exec uv run p2pcalc "$@"
else
  echo "Connecting to peer-1: ${CONNECT_ADDR}"
  exec uv run p2pcalc --connect "${CONNECT_ADDR}" "$@"
fi
