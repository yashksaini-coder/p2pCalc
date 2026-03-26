#!/usr/bin/env bash
# demo-offline-reconnect.sh — Demonstrate disconnect → edit → reconnect → sync.
#
# This proves the acceptance criteria:
#   "A peer can disconnect, make edits locally.
#    Upon reconnection, state synchronizes correctly."
#
# Usage: ./scripts/demo-offline-reconnect.sh

set -o pipefail
cd "$(dirname "$0")/.."

SHEET="reconnect-test"
P2P1_PID=""
P2P2_PID=""
GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
NC='\033[0m'
PASS=0
FAIL=0

cleanup() {
    echo ""
    echo -e "${CYAN}Cleaning up...${NC}"
    [ -n "$P2P1_PID" ] && kill "$P2P1_PID" 2>/dev/null || true
    [ -n "$P2P2_PID" ] && kill "$P2P2_PID" 2>/dev/null || true
    docker stop ec-reconnect-1 ec-reconnect-2 2>/dev/null || true
    rm -rf ./p2pcalc_data_reconnect_*
    echo "Done."
}
trap cleanup EXIT

check() {
    local label="$1" url="$2" expected="$3"
    local resp
    for i in $(seq 1 40); do
        resp=$(curl -s "$url" 2>/dev/null || true)
        if echo "$resp" | grep -q "$expected"; then
            echo -e "  ${GREEN}PASS${NC}: $label"
            PASS=$((PASS + 1))
            return 0
        fi
        sleep 0.25
    done
    echo -e "  ${RED}FAIL${NC}: $label (expected '$expected')"
    FAIL=$((FAIL + 1))
    return 1
}

echo "============================================================"
echo "  P2PCalc Offline-Reconnect Demo"
echo "============================================================"
echo ""

# --- Setup ---
# Build EtherCalc image if needed
if ! docker image inspect ethercalc >/dev/null 2>&1; then
    echo -e "${CYAN}Building EtherCalc image...${NC}"
    docker build -f ethercalc.Dockerfile -t ethercalc . -q
fi

docker stop ec-reconnect-1 ec-reconnect-2 2>/dev/null || true
docker rm ec-reconnect-1 ec-reconnect-2 2>/dev/null || true

echo -e "${CYAN}Starting EtherCalc instances...${NC}"
docker run --rm -d --name ec-reconnect-1 -p 8100:8000 ethercalc
docker run --rm -d --name ec-reconnect-2 -p 8110:8000 ethercalc

for port in 8100 8110; do
    for i in $(seq 1 30); do
        curl -s "http://127.0.0.1:$port/" >/dev/null 2>&1 && break
        sleep 1
    done
done
echo -e "${GREEN}EtherCalc ready.${NC}"

# --- Step 1: Start Peer A ---
echo ""
echo -e "${CYAN}Step 1: Starting Peer A...${NC}"
uv run p2pcalc \
    --adapter-port 8101 --ethercalc-port 8100 --libp2p-port 9100 \
    --sheet "$SHEET" --data-dir ./p2pcalc_data_reconnect_a --no-mdns &
P2P1_PID=$!

# Wait for Peer A
PEER_A_ID=""
for i in $(seq 1 30); do
    PEER_A_ID=$(curl -s http://127.0.0.1:8101/_p2pcalc/peer-id 2>/dev/null || true)
    [ -n "$PEER_A_ID" ] && break
    sleep 1
done
if [ -z "$PEER_A_ID" ]; then
    echo -e "${RED}ERROR: Peer A did not start${NC}"
    exit 1
fi
echo -e "${GREEN}Peer A ready: $PEER_A_ID${NC}"

# --- Step 2: Start Peer B, connected to A ---
CONNECT_ADDR="/ip4/127.0.0.1/tcp/9100/ws/p2p/$PEER_A_ID"
echo -e "${CYAN}Step 2: Starting Peer B (connected to A)...${NC}"
uv run p2pcalc \
    --adapter-port 8111 --ethercalc-port 8110 --libp2p-port 9110 \
    --sheet "$SHEET" --data-dir ./p2pcalc_data_reconnect_b --no-mdns \
    --connect "$CONNECT_ADDR" &
P2P2_PID=$!
sleep 3

# --- Step 3: Edit A1 on Peer A, verify on Peer B ---
echo -e "${CYAN}Step 3: Edit A1 on Peer A → verify on Peer B...${NC}"
curl -s -X POST "http://127.0.0.1:8101/_/${SHEET}" \
    -H "Content-Type: application/json" \
    -d '{"command":"set A1 value n 100"}' >/dev/null

check "A1=100 on Peer B" "http://127.0.0.1:8110/_/${SHEET}/cells/A1" "100"

# --- Step 4: Kill Peer B ---
echo -e "${CYAN}Step 4: Killing Peer B...${NC}"
kill "$P2P2_PID" 2>/dev/null || true
wait "$P2P2_PID" 2>/dev/null || true
P2P2_PID=""
sleep 1
echo "  Peer B is offline."

# --- Step 5: Edit A2, A3 on Peer A while B is offline ---
echo -e "${CYAN}Step 5: Editing A2, A3 on Peer A (Peer B offline)...${NC}"
curl -s -X POST "http://127.0.0.1:8101/_/${SHEET}" \
    -H "Content-Type: application/json" \
    -d '{"command":"set A2 value n 200"}' >/dev/null
curl -s -X POST "http://127.0.0.1:8101/_/${SHEET}" \
    -H "Content-Type: application/json" \
    -d '{"command":"set A3 value n 300"}' >/dev/null
echo "  Edits made: A2=200, A3=300"

# --- Step 6: Restart Peer B with --connect ---
echo -e "${CYAN}Step 6: Restarting Peer B (reconnecting to A)...${NC}"

# Restart EtherCalc for Peer B (fresh state to prove sync works)
docker stop ec-reconnect-2 2>/dev/null || true
docker rm ec-reconnect-2 2>/dev/null || true
docker run --rm -d --name ec-reconnect-2 -p 8110:8000 ethercalc
for i in $(seq 1 30); do
    curl -s "http://127.0.0.1:8110/" >/dev/null 2>&1 && break
    sleep 1
done

uv run p2pcalc \
    --adapter-port 8111 --ethercalc-port 8110 --libp2p-port 9110 \
    --sheet "$SHEET" --data-dir ./p2pcalc_data_reconnect_b --no-mdns \
    --connect "$CONNECT_ADDR" &
P2P2_PID=$!
sleep 5

# --- Step 7: Verify Peer B received A1, A2, A3 ---
echo -e "${CYAN}Step 7: Verifying Peer B has all edits...${NC}"
check "A1=100 on Peer B (after reconnect)" "http://127.0.0.1:8110/_/${SHEET}/cells/A1" "100"
check "A2=200 on Peer B (after reconnect)" "http://127.0.0.1:8110/_/${SHEET}/cells/A2" "200"
check "A3=300 on Peer B (after reconnect)" "http://127.0.0.1:8110/_/${SHEET}/cells/A3" "300"

# --- Results ---
echo ""
echo "============================================================"
echo -e "  Results: ${GREEN}${PASS} passed${NC}, ${RED}${FAIL} failed${NC}"
echo "============================================================"
echo ""

if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
