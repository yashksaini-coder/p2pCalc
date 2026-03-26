"""Configuration for P2PCalc — decentralized spreadsheet collaboration."""

from libp2p.custom_types import TProtocol

# --- Ports ---
DEFAULT_LIBP2P_PORT = 9000
DEFAULT_ADAPTER_PORT = 8001
DEFAULT_ETHERCALC_PORT = 8000

# --- Data ---
DATA_DIR = "./p2pcalc_data"
DEFAULT_SHEET_ID = "default"

# --- GossipSub ---
GOSSIPSUB_PROTOCOL_ID = TProtocol("/meshsub/1.1.0")
TOPIC_PREFIX = "/p2pcalc/sheet/"

GOSSIPSUB_DEGREE = 6
GOSSIPSUB_DEGREE_LOW = 4
GOSSIPSUB_DEGREE_HIGH = 8
GOSSIPSUB_HEARTBEAT_INTERVAL = 1
GOSSIPSUB_HEARTBEAT_INITIAL_DELAY = 0.5
GOSSIPSUB_TIME_TO_LIVE = 60
GOSSIPSUB_GOSSIP_WINDOW = 3
GOSSIPSUB_GOSSIP_HISTORY = 5

# --- Stream protocol for state sync ---
SYNC_PROTOCOL_ID = TProtocol("/p2pcalc/sync/1.0.0")

# --- Message types ---
MSG_OPERATION = "OPERATION"
MSG_STATE_REQUEST = "STATE_REQUEST"
MSG_STATE_RESPONSE = "STATE_RESPONSE"

# --- mDNS ---
MDNS_ENABLED_DEFAULT = True

# --- DHT ---
DHT_ENABLED_DEFAULT = False

# --- Dedup ---
MAX_SEEN_OPS = 10_000
