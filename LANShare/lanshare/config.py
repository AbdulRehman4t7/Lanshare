"""Global constants for LANShare."""
import os
import shutil
from pathlib import Path


def _default_save_dir() -> Path:
    home_dl = Path.home() / "Downloads" / "LANShare"
    try:
        home_free = shutil.disk_usage(Path.home()).free
        if home_free < 2 * 1024 * 1024 * 1024 and os.path.isdir("D:\\"):
            d_free = shutil.disk_usage("D:\\").free
            if d_free > home_free:
                return Path("D:/LANShare_Downloads")
    except OSError:
        pass
    return home_dl

APP_NAME = "LANShare"
VERSION = "1.0.0"

# --- Networking -------------------------------------------------------------
DISCOVERY_PORT = 50505           # UDP: receivers announce themselves here
DISCOVERY_MULTICAST = "239.255.50.5"  # UDP multicast group for LAN discovery
TRANSFER_PORT = 50506            # TCP: the actual file data
CHUNK_SIZE = 1024 * 1024         # 1 MiB read/write chunk (good for gigabit LAN)
SOCKET_BUFFER = 4 * 1024 * 1024  # 4 MiB send / receive buffers
CONNECT_TIMEOUT = 8.0            # seconds to wait while connecting
SOCKET_TIMEOUT = 30.0            # seconds of silence before a transfer is aborted
DECISION_TIMEOUT = 120.0         # seconds the sender waits for receiver to accept
BEACON_INTERVAL = 1.5            # seconds between discovery announcements
PEER_EXPIRY = 6.0                # seconds before a silent receiver disappears

# --- Protocol ---------------------------------------------------------------
MAGIC = b"LSHR"
PROTOCOL_VERSION = 1
MAX_HEADER_BYTES = 128 * 1024 * 1024   # a manifest of ~500k files still fits
DIGEST_SIZE = 32                       # SHA-256 digest after every file
PART_SUFFIX = ".lanshare-part"         # temp name while a file is arriving

# --- Local storage ----------------------------------------------------------
DATA_DIR = Path.home() / ".lanshare"
SETTINGS_FILE = DATA_DIR / "settings.json"
HISTORY_FILE = DATA_DIR / "history.json"
DEFAULT_SAVE_DIR = _default_save_dir()
HISTORY_LIMIT = 2000
