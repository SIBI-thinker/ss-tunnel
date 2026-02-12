"""
SS-Tunnel Common Utilities
Shared types, constants, and helpers used by both client and server.
"""

import enum
import time
import uuid
import hashlib
import logging
import platform
from dataclasses import dataclass, field, asdict
from typing import Optional

# ─── Constants ────────────────────────────────────────────────────────────────

BANNER = r"""
  ____  ____    _____                       _
 / ___||  _ \  |_   _|   _ _ __  _ __   ___| |
 \___ \| |_) |   | || | | | '_ \| '_ \ / _ \ |
  ___) |  __/    | || |_| | | | | | | |  __/ |
 |____/|_|       |_| \__,_|_| |_|_| |_|\___|_|
                  Secure Tunnel v1.0.0
"""

PROTOCOL_VERSION = 1
HEARTBEAT_INTERVAL = 15  # seconds
HEARTBEAT_TIMEOUT = 45   # seconds
BUFFER_SIZE = 65536       # 64 KB


# ─── Enums ────────────────────────────────────────────────────────────────────

class MessageType(str, enum.Enum):
    """Wire protocol message types."""
    # Control messages
    AUTH_REQ = "auth_req"
    AUTH_RESP = "auth_resp"
    HEARTBEAT = "heartbeat"
    HEARTBEAT_ACK = "heartbeat_ack"

    # Tunnel management
    TUNNEL_REQ = "tunnel_req"
    TUNNEL_RESP = "tunnel_resp"
    TUNNEL_CLOSE = "tunnel_close"

    # Data transport
    CONN_OPEN = "conn_open"
    CONN_CLOSE = "conn_close"
    DATA = "data"

    # Status
    ERROR = "error"
    STATUS = "status"


class TunnelProto(str, enum.Enum):
    """Supported tunnel protocols."""
    HTTP = "http"
    HTTPS = "https"
    TCP = "tcp"
    UDP = "udp"


class TunnelState(str, enum.Enum):
    """Tunnel lifecycle states."""
    CREATING = "creating"
    ACTIVE = "active"
    CLOSING = "closing"
    CLOSED = "closed"
    ERROR = "error"


# ─── Data Classes ─────────────────────────────────────────────────────────────

@dataclass
class TunnelInfo:
    """Represents a tunnel instance."""
    tunnel_id: str = ""
    name: str = ""
    proto: str = "http"
    local_addr: str = "127.0.0.1"
    local_port: int = 0
    remote_port: int = 0
    subdomain: str = ""
    public_url: str = ""
    state: str = TunnelState.CREATING.value
    created_at: float = field(default_factory=time.time)
    client_id: str = ""
    total_connections: int = 0
    active_connections: int = 0
    bytes_in: int = 0
    bytes_out: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "TunnelInfo":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ConnectionInfo:
    """Represents a proxied connection."""
    conn_id: str = ""
    tunnel_id: str = ""
    client_addr: str = ""
    started_at: float = field(default_factory=time.time)
    bytes_in: int = 0
    bytes_out: int = 0
    status: str = "open"


@dataclass
class RequestLog:
    """HTTP request log entry."""
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    tunnel_id: str = ""
    method: str = ""
    path: str = ""
    status_code: int = 0
    request_headers: dict = field(default_factory=dict)
    response_headers: dict = field(default_factory=dict)
    request_size: int = 0
    response_size: int = 0
    duration_ms: float = 0
    client_ip: str = ""
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def generate_id(prefix: str = "") -> str:
    """Generate a unique ID."""
    uid = uuid.uuid4().hex[:16]
    return f"{prefix}{uid}" if prefix else uid


def generate_subdomain() -> str:
    """Generate a random subdomain."""
    return uuid.uuid4().hex[:8]


def hash_token(token: str) -> str:
    """Hash an auth token."""
    return hashlib.sha256(token.encode()).hexdigest()


def format_bytes(nbytes: int) -> str:
    """Format bytes to human-readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if nbytes < 1024:
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024
    return f"{nbytes:.1f} PB"


def format_duration(seconds: float) -> str:
    """Format duration to human-readable string."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    elif seconds < 3600:
        return f"{seconds / 60:.1f}m"
    else:
        return f"{seconds / 3600:.1f}h"


def get_system_info() -> dict:
    """Get system information for client identification."""
    return {
        "os": platform.system(),
        "os_version": platform.version(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "hostname": platform.node(),
    }


def setup_logging(level: str = "INFO", log_file: str = "") -> logging.Logger:
    """Setup logging configuration."""
    logger = logging.getLogger("ss-tunnel")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = logging.Formatter(
        "%(asctime)s │ %(levelname)-7s │ %(message)s",
        datefmt="%H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    if log_file:
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger
