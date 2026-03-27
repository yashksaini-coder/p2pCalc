#!/usr/bin/env bash
# demo.sh — Start the full P2PCalc 2-peer demo.
# Usage: ./demo.sh
# Stop:  Press Ctrl+C (cleans up all processes and containers)

set -eo pipefail
cd "$(dirname "$0")"

SHEET="my-sheet"
P2P1_PID=""
P2P2_PID=""

# ── Colors ────────────────────────────────────────────────────
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

# ── Cleanup ───────────────────────────────────────────────────
cleanup() {
    echo ""
    echo -e "${CYAN}Shutting down...${NC}"
    [ -n "$P2P1_PID" ] && kill "$P2P1_PID" 2>/dev/null
    [ -n "$P2P2_PID" ] && kill "$P2P2_PID" 2>/dev/null
    docker stop ethercalc-1 ethercalc-2 2>/dev/null || true
    echo -e "${GREEN}Done.${NC}"
}
trap cleanup EXIT

# ── Preflight checks ─────────────────────────────────────────
echo -e "${BOLD}P2PCalc Demo${NC}"
echo ""

for cmd in docker uv curl; do
    if ! command -v "$cmd" &>/dev/null; then
        echo "ERROR: '$cmd' is required but not found."
        exit 1
    fi
done

if ! docker info &>/dev/null 2>&1; then
    echo "ERROR: Docker daemon is not running."
    exit 1
fi

# ── Build EtherCalc image ────────────────────────────────────
if docker image inspect ethercalc >/dev/null 2>&1; then
    echo -e "${DIM}EtherCalc image found (cached).${NC}"
else
    echo -e "${CYAN}Building EtherCalc image...${NC}"
    docker build -f ethercalc.Dockerfile -t ethercalc . -q
fi

# ── Stop leftover containers ─────────────────────────────────
docker stop ethercalc-1 ethercalc-2 2>/dev/null || true
docker rm ethercalc-1 ethercalc-2 2>/dev/null || true

# ── Clean stale data from previous runs ──────────────────────
rm -rf p2pcalc_data/

# ── Start EtherCalc instances ────────────────────────────────
echo -e "${CYAN}Starting EtherCalc instances...${NC}"
docker run --rm -d --name ethercalc-1 -p 8000:8000 ethercalc >/dev/null
docker run --rm -d --name ethercalc-2 -p 8010:8000 ethercalc >/dev/null

echo -e "${CYAN}Waiting for EtherCalc to be ready...${NC}"
for port in 8000 8010; do
    for i in $(seq 1 30); do
        if curl -s "http://127.0.0.1:$port/" >/dev/null 2>&1; then
            break
        fi
        sleep 1
    done
done
echo -e "${GREEN}EtherCalc ready.${NC}"

# ── Install dependencies (if needed) ─────────────────────────
uv sync --quiet 2>/dev/null || true

# ── Start Peer 1 ─────────────────────────────────────────────
echo -e "${CYAN}Starting Peer 1...${NC}"
uv run p2pcalc \
    --adapter-port 8001 \
    --ethercalc-port 8000 \
    --libp2p-port 9000 \
    --data-dir ./p2pcalc_data/peer1 \
    --no-mdns \
    --sheet "$SHEET" &
P2P1_PID=$!

# Wait for Peer 1 to be ready
PEER1_ID=""
for i in $(seq 1 30); do
    PEER1_ID=$(curl -s http://127.0.0.1:8001/_p2pcalc/peer-id 2>/dev/null || true)
    if [ -n "$PEER1_ID" ]; then
        break
    fi
    sleep 1
done

if [ -z "$PEER1_ID" ]; then
    echo "ERROR: Peer 1 did not start. Check logs above."
    exit 1
fi

# ── Start Peer 2, connecting to Peer 1 ───────────────────────
CONNECT_ADDR="/ip4/127.0.0.1/tcp/9000/ws/p2p/$PEER1_ID"
echo -e "${CYAN}Starting Peer 2 (connecting to Peer 1)...${NC}"
uv run p2pcalc \
    --adapter-port 8011 \
    --ethercalc-port 8010 \
    --libp2p-port 9010 \
    --data-dir ./p2pcalc_data/peer2 \
    --no-mdns \
    --sheet "$SHEET" \
    --connect "$CONNECT_ADDR" &
P2P2_PID=$!

# Wait for Peer 2 to be ready
for i in $(seq 1 15); do
    if curl -s http://127.0.0.1:8011/_p2pcalc/peer-id >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

# ── Seed demo edits to show P2P sync visually ────────────────
sleep 2
echo -e "${CYAN}Seeding demo cells to show P2P sync...${NC}"
curl -s -X POST "http://127.0.0.1:8001/_/$SHEET" \
    -H 'Content-Type: application/json' \
    -d '{"command":"set A1 value n 42"}' >/dev/null
sleep 0.3
curl -s -X POST "http://127.0.0.1:8011/_/$SHEET" \
    -H 'Content-Type: application/json' \
    -d '{"command":"set B1 value n 99"}' >/dev/null
sleep 0.3
curl -s -X POST "http://127.0.0.1:8001/_/$SHEET" \
    -H 'Content-Type: application/json' \
    -d '{"command":"set A2 text t Hello from Peer 1"}' >/dev/null
sleep 0.3
curl -s -X POST "http://127.0.0.1:8011/_/$SHEET" \
    -H 'Content-Type: application/json' \
    -d '{"command":"set B2 text t Hello from Peer 2"}' >/dev/null
echo -e "${GREEN}Done — waiting for P2P sync to settle...${NC}"
sleep 2

# ── Banner ────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}  P2PCalc 2-Peer Demo Running${NC}"
echo -e "${GREEN}============================================================${NC}"
echo ""
echo -e "  ${BOLD}Real-time collab (same EtherCalc, socket.io):${NC}"
echo -e "    Adapter:  ${CYAN}http://localhost:8001/$SHEET${NC}"
echo -e "    Raw EC:   ${CYAN}http://localhost:8000/$SHEET${NC}"
echo ""
echo -e "  ${BOLD}P2P sync (separate EtherCalc, synced via libp2p):${NC}"
echo -e "    Peer 2:   ${CYAN}http://localhost:8011/$SHEET${NC}"
echo ""
echo -e "${GREEN}------------------------------------------------------------${NC}"
echo -e "  Edit a cell on :8001 → see it ${BOLD}instantly${NC} on :8000 (blue highlight)"
echo -e "  Seeded cells (A1, B1, A2, B2) appear on ${BOLD}all three${NC} tabs via P2P"
echo -e ""
echo -e "  ${BOLD}Try it:${NC} send an edit to one peer, see it on the other:"
echo -e "  ${DIM}curl -X POST http://localhost:8001/_/$SHEET \\${NC}"
echo -e "  ${DIM}  -H 'Content-Type: application/json' \\${NC}"
echo -e "  ${DIM}  -d '{\"command\":\"set C1 value n 123\"}'${NC}"
echo -e ""
echo -e "  Press ${BOLD}Ctrl+C${NC} to stop everything."
echo -e "${GREEN}============================================================${NC}"
echo ""

# ── Open browsers ─────────────────────────────────────────────
open_url() {
    if command -v xdg-open &>/dev/null; then
        xdg-open "$1" 2>/dev/null &
    elif command -v open &>/dev/null; then
        open "$1" 2>/dev/null &
    fi
}

open_url "http://localhost:8001/$SHEET"
sleep 0.5
open_url "http://localhost:8000/$SHEET"
sleep 0.5
open_url "http://localhost:8011/$SHEET"

# ── Wait until Ctrl+C ────────────────────────────────────────
wait
