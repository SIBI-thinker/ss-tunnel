"""
SS-Tunnel Wire Protocol
Binary + JSON hybrid protocol for efficient tunnel communication.

Frame Format:
┌──────────┬──────────┬──────────┬──────────────────┬─────────┐
│ Magic(2) │ Ver(1)   │ Type(1)  │ Payload Len(4)   │ Payload │
│ 0x53 0x54│          │          │ (big-endian)      │ (JSON)  │
└──────────┴──────────┴──────────┴──────────────────┴─────────┘

Data Frame Format (for bulk data transfer):
┌──────────┬──────────┬──────────┬──────────────────┬──────────┬─────────┐
│ Magic(2) │ Ver(1)   │ Type(1)  │ Header Len(4)    │ Header   │ Data    │
│ 0x53 0x54│          │ DATA     │ (big-endian)      │ (JSON)  │ (raw)   │
└──────────┴──────────┴──────────┴──────────────────┴──────────┴─────────┘
"""

import json
import struct
import asyncio
import logging
from typing import Optional, Any

from .common import MessageType, PROTOCOL_VERSION

logger = logging.getLogger("ss-tunnel")

# Protocol constants
MAGIC = b"\x53\x54"  # "ST" for SS-Tunnel
HEADER_SIZE = 8       # magic(2) + version(1) + type(1) + length(4)
MAX_PAYLOAD_SIZE = 10 * 1024 * 1024  # 10 MB max payload

# Message type to byte mapping
MSG_TYPE_MAP = {
    MessageType.AUTH_REQ: 0x01,
    MessageType.AUTH_RESP: 0x02,
    MessageType.HEARTBEAT: 0x03,
    MessageType.HEARTBEAT_ACK: 0x04,
    MessageType.TUNNEL_REQ: 0x10,
    MessageType.TUNNEL_RESP: 0x11,
    MessageType.TUNNEL_CLOSE: 0x12,
    MessageType.CONN_OPEN: 0x20,
    MessageType.CONN_CLOSE: 0x21,
    MessageType.DATA: 0x30,
    MessageType.ERROR: 0xE0,
    MessageType.STATUS: 0xF0,
}

# Reverse mapping
BYTE_TYPE_MAP = {v: k for k, v in MSG_TYPE_MAP.items()}


class ProtocolError(Exception):
    """Protocol-level error."""
    pass


class Message:
    """Represents a protocol message."""

    def __init__(self, msg_type: MessageType, payload: dict = None, data: bytes = None):
        self.msg_type = msg_type
        self.payload = payload or {}
        self.data = data  # Raw binary data (for DATA messages)

    def __repr__(self):
        return f"Message(type={self.msg_type.value}, payload_keys={list(self.payload.keys())})"


def encode_message(msg: Message) -> bytes:
    """Encode a Message into wire format bytes."""
    type_byte = MSG_TYPE_MAP.get(msg.msg_type)
    if type_byte is None:
        raise ProtocolError(f"Unknown message type: {msg.msg_type}")

    if msg.msg_type == MessageType.DATA and msg.data is not None:
        # Data frame: header JSON + raw data
        header_json = json.dumps(msg.payload, separators=(",", ":")).encode("utf-8")
        total_len = len(header_json) + 4 + len(msg.data)  # 4 bytes for header length
        frame = bytearray()
        frame += MAGIC
        frame += struct.pack("!B", PROTOCOL_VERSION)
        frame += struct.pack("!B", type_byte)
        frame += struct.pack("!I", total_len)
        frame += struct.pack("!I", len(header_json))
        frame += header_json
        frame += msg.data
        return bytes(frame)
    else:
        # Control frame: JSON payload
        payload_json = json.dumps(msg.payload, separators=(",", ":")).encode("utf-8")
        frame = bytearray()
        frame += MAGIC
        frame += struct.pack("!B", PROTOCOL_VERSION)
        frame += struct.pack("!B", type_byte)
        frame += struct.pack("!I", len(payload_json))
        frame += payload_json
        return bytes(frame)


async def read_message(reader: asyncio.StreamReader) -> Optional[Message]:
    """Read and decode a single message from the stream."""
    try:
        # Read header
        header = await reader.readexactly(HEADER_SIZE)

        # Validate magic bytes
        if header[:2] != MAGIC:
            raise ProtocolError(f"Invalid magic bytes: {header[:2].hex()}")

        # Parse header
        version = header[2]
        type_byte = header[3]
        payload_len = struct.unpack("!I", header[4:8])[0]

        # Validate
        if version != PROTOCOL_VERSION:
            raise ProtocolError(f"Unsupported protocol version: {version}")

        msg_type = BYTE_TYPE_MAP.get(type_byte)
        if msg_type is None:
            raise ProtocolError(f"Unknown message type byte: {type_byte:#x}")

        if payload_len > MAX_PAYLOAD_SIZE:
            raise ProtocolError(f"Payload too large: {payload_len} bytes")

        if payload_len == 0:
            return Message(msg_type, {})

        # Read payload
        raw_payload = await reader.readexactly(payload_len)

        if msg_type == MessageType.DATA:
            # Data frame: parse header length, then split
            header_len = struct.unpack("!I", raw_payload[:4])[0]
            header_json = raw_payload[4:4 + header_len]
            data = raw_payload[4 + header_len:]
            payload = json.loads(header_json.decode("utf-8"))
            return Message(msg_type, payload, data)
        else:
            payload = json.loads(raw_payload.decode("utf-8"))
            return Message(msg_type, payload)

    except asyncio.IncompleteReadError:
        return None
    except json.JSONDecodeError as e:
        raise ProtocolError(f"Invalid JSON payload: {e}")


async def send_message(writer: asyncio.StreamWriter, msg: Message) -> None:
    """Encode and send a message."""
    data = encode_message(msg)
    writer.write(data)
    await writer.drain()


def make_auth_req(token: str, client_info: dict = None) -> Message:
    """Create an authentication request."""
    return Message(MessageType.AUTH_REQ, {
        "token": token,
        "client_info": client_info or {},
        "protocol_version": PROTOCOL_VERSION,
    })


def make_auth_resp(success: bool, client_id: str = "", error: str = "") -> Message:
    """Create an authentication response."""
    return Message(MessageType.AUTH_RESP, {
        "success": success,
        "client_id": client_id,
        "error": error,
    })


def make_tunnel_req(tunnel_info: dict) -> Message:
    """Create a tunnel request."""
    return Message(MessageType.TUNNEL_REQ, {"tunnel": tunnel_info})


def make_tunnel_resp(success: bool, tunnel_info: dict = None, error: str = "") -> Message:
    """Create a tunnel response."""
    return Message(MessageType.TUNNEL_RESP, {
        "success": success,
        "tunnel": tunnel_info or {},
        "error": error,
    })


def make_conn_open(conn_id: str, tunnel_id: str, client_addr: str = "") -> Message:
    """Notify client of a new incoming connection."""
    return Message(MessageType.CONN_OPEN, {
        "conn_id": conn_id,
        "tunnel_id": tunnel_id,
        "client_addr": client_addr,
    })


def make_conn_close(conn_id: str, tunnel_id: str) -> Message:
    """Notify of connection close."""
    return Message(MessageType.CONN_CLOSE, {
        "conn_id": conn_id,
        "tunnel_id": tunnel_id,
    })


def make_data(conn_id: str, tunnel_id: str, data: bytes) -> Message:
    """Create a data transfer message."""
    return Message(MessageType.DATA, {
        "conn_id": conn_id,
        "tunnel_id": tunnel_id,
    }, data)


def make_heartbeat() -> Message:
    """Create a heartbeat message."""
    return Message(MessageType.HEARTBEAT, {"ts": __import__("time").time()})


def make_heartbeat_ack() -> Message:
    """Create a heartbeat acknowledgment."""
    return Message(MessageType.HEARTBEAT_ACK, {"ts": __import__("time").time()})


def make_error(code: str, message: str) -> Message:
    """Create an error message."""
    return Message(MessageType.ERROR, {"code": code, "message": message})


def make_tunnel_close(tunnel_id: str, reason: str = "") -> Message:
    """Create a tunnel close message."""
    return Message(MessageType.TUNNEL_CLOSE, {
        "tunnel_id": tunnel_id,
        "reason": reason,
    })
