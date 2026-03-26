#!/usr/bin/env bash
# run-local-demo.sh — Start a 2-peer local demo without Docker Compose.
# Usage: ./scripts/run-local-demo.sh
# Stop:  Press Ctrl+C (kills all background processes)

set -eo pipefail
cd "$(dirname "$0")/.."

SHEET="my-sheet"
P2P1_PID=""
P2P2_PID=""

# Colors
GREEN='\033[0;32m'
CYAN='\033[0;36m'
NC='\033[0m'

# Cleanup on exit
cleanup() {
    echo ""
    echo -e "${CYAN}Shutting down...${NC}"
    [ -n "$P2P1_PID" ] && kill "$P2P1_PID" 2>/dev/null
    [ -n "$P2P2_PID" ] && kill "$P2P2_PID" 2>/dev/null
    docker stop ethercalc-1 ethercalc-2 2>/dev/null || true
    echo "Done."
}
trap cleanup EXIT

# Build EtherCalc image only if it doesn't exist
if docker image inspect ethercalc >/dev/null 2>&1; then
    echo -e "${CYAN}EtherCalc image found (cached).${NC}"
else
    echo -e "${CYAN}Building EtherCalc image...${NC}"
    docker build -f ethercalc.Dockerfile -t ethercalc . -q
fi

# Stop any leftover containers with same names
docker stop ethercalc-1 ethercalc-2 2>/dev/null || true
docker rm ethercalc-1 ethercalc-2 2>/dev/null || true

# Start two EtherCalc instances
echo -e "${CYAN}Starting EtherCalc instances...${NC}"
docker run --rm -d --name ethercalc-1 -p 8000:8000 ethercalc
docker run --rm -d --name ethercalc-2 -p 8010:8000 ethercalc

# Wait for EtherCalc to be ready
echo -e "${CYAN}Waiting for EtherCalc...${NC}"
for port in 8000 8010; do
    for i in $(seq 1 30); do
        if curl -s "http://127.0.0.1:$port/" >/dev/null 2>&1; then
            break
        fi
        sleep 1
    done
done
echo -e "${GREEN}EtherCalc ready.${NC}"

# Start Peer 1
echo -e "${CYAN}Starting Peer 1...${NC}"
uv run p2pcalc \
    --adapter-port 8001 \
    --ethercalc-port 8000 \
    --libp2p-port 9000 \
    --sheet "$SHEET" &
P2P1_PID=$!

# Wait for Peer 1 to be ready and extract its peer ID
PEER1_ID=""
for i in $(seq 1 30); do
    PEER1_ID=$(curl -s http://127.0.0.1:8001/_p2pcalc/peer-id 2>/dev/null || true)
    if [ -n "$PEER1_ID" ]; then
        break
    fi
    sleep 1
done

if [ -z "$PEER1_ID" ]; then
    echo "ERROR: Could not get Peer 1 ID. Check logs above."
    exit 1
fi

echo -e "${GREEN}Peer 1 ID: $PEER1_ID${NC}"

# Start Peer 2, connecting to Peer 1
CONNECT_ADDR="/ip4/127.0.0.1/tcp/9000/ws/p2p/$PEER1_ID"
echo -e "${CYAN}Starting Peer 2 (connecting to Peer 1)...${NC}"
uv run p2pcalc \
    --adapter-port 8011 \
    --ethercalc-port 8010 \
    --libp2p-port 9010 \
    --sheet "$SHEET" \
    --connect "$CONNECT_ADDR" &
P2P2_PID=$!

sleep 3

# Open browsers
echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}  2-Peer Local Demo Running${NC}"
echo -e "${GREEN}============================================================${NC}"
echo -e "  Peer 1: ${CYAN}http://localhost:8001/$SHEET${NC}"
echo -e "  Peer 2: ${CYAN}http://localhost:8011/$SHEET${NC}"
echo -e ""
echo -e "  Dashboard: ${CYAN}http://localhost:8001/_p2pcalc/dashboard${NC}"
echo -e "  Dashboard: ${CYAN}http://localhost:8011/_p2pcalc/dashboard${NC}"
echo -e "${GREEN}============================================================${NC}"
echo -e "  Edit in one browser → changes appear in the other!"
echo -e "  Press Ctrl+C to stop everything."
echo -e "${GREEN}============================================================${NC}"
echo ""

# Open in browser
if command -v xdg-open &>/dev/null; then
    xdg-open "http://localhost:8001/$SHEET" 2>/dev/null &
    sleep 1
    xdg-open "http://localhost:8011/$SHEET" 2>/dev/null &
elif command -v open &>/dev/null; then
    open "http://localhost:8001/$SHEET"
    sleep 1
    open "http://localhost:8011/$SHEET"
fi

# Wait for background processes until Ctrl+C
wait
