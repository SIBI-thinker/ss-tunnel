"""
SS-Tunnel Server - Tunnel Manager
Manages all active tunnels, client sessions, and connection routing.
"""

import asyncio
import time
import logging
from typing import Optional
from collections import defaultdict

from ..common import (
    TunnelInfo, ConnectionInfo, RequestLog,
    TunnelState, generate_id, generate_subdomain,
)

logger = logging.getLogger("ss-tunnel")


class ClientSession:
    """Represents a connected client."""

    def __init__(self, client_id: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.client_id = client_id
        self.reader = reader
        self.writer = writer
        self.tunnels: dict[str, TunnelInfo] = {}
        self.connected_at = time.time()
        self.last_heartbeat = time.time()
        self.authenticated = False
        self.client_info: dict = {}
        self._lock = asyncio.Lock()

    @property
    def is_alive(self) -> bool:
        return (time.time() - self.last_heartbeat) < 45

    async def send(self, data: bytes):
        async with self._lock:
            self.writer.write(data)
            await self.writer.drain()


class TunnelManager:
    """
    Central manager for all tunnels and connections.
    Routes incoming traffic to the correct client session.
    """

    def __init__(self, config: dict):
        self.config = config
        self._clients: dict[str, ClientSession] = {}
        self._tunnels: dict[str, TunnelInfo] = {}
        self._subdomain_map: dict[str, str] = {}     # subdomain -> tunnel_id
        self._tcp_port_map: dict[int, str] = {}       # port -> tunnel_id
        self._tunnel_to_client: dict[str, str] = {}   # tunnel_id -> client_id
        self._connections: dict[str, ConnectionInfo] = {}
        self._conn_writers: dict[str, asyncio.StreamWriter] = {}
        self._request_logs: list[RequestLog] = []
        self._max_logs = 1000
        self._lock = asyncio.Lock()

        # TCP port allocation range
        port_range = config.get("server", {}).get("tcp_port_range", {})
        self._tcp_port_min = port_range.get("min", 20000)
        self._tcp_port_max = port_range.get("max", 30000)
        self._used_tcp_ports: set[int] = set()

        # Limits
        limits = config.get("limits", {})
        self._max_tunnels_per_client = limits.get("max_tunnels_per_client", 10)
        self._max_connections_per_tunnel = limits.get("max_connections_per_tunnel", 100)

    # ─── Client Management ────────────────────────────────────────────────

    def register_client(self, session: ClientSession) -> None:
        """Register a new client session."""
        self._clients[session.client_id] = session
        logger.info(f"Client registered: {session.client_id}")

    def unregister_client(self, client_id: str) -> list[str]:
        """Unregister a client and return list of tunnel IDs to clean up."""
        session = self._clients.pop(client_id, None)
        if not session:
            return []

        tunnel_ids = list(session.tunnels.keys())
        for tid in tunnel_ids:
            self._remove_tunnel(tid)

        logger.info(f"Client unregistered: {client_id} (removed {len(tunnel_ids)} tunnels)")
        return tunnel_ids

    def get_client(self, client_id: str) -> Optional[ClientSession]:
        return self._clients.get(client_id)

    def get_client_for_tunnel(self, tunnel_id: str) -> Optional[ClientSession]:
        client_id = self._tunnel_to_client.get(tunnel_id)
        if client_id:
            return self._clients.get(client_id)
        return None

    # ─── Tunnel Management ────────────────────────────────────────────────

    async def create_tunnel(self, client_id: str, tunnel_req: dict) -> TunnelInfo:
        """Create a new tunnel for a client."""
        session = self._clients.get(client_id)
        if not session:
            raise ValueError("Client not found")

        if len(session.tunnels) >= self._max_tunnels_per_client:
            raise ValueError(f"Maximum tunnels ({self._max_tunnels_per_client}) reached")

        proto = tunnel_req.get("proto", "http")
        tunnel_id = generate_id("tun-")
        base_domain = self.config.get("server", {}).get("base_domain", "tunnel.local")

        tunnel = TunnelInfo(
            tunnel_id=tunnel_id,
            name=tunnel_req.get("name", ""),
            proto=proto,
            local_addr=tunnel_req.get("local_addr", "127.0.0.1"),
            local_port=tunnel_req.get("local_port", 0),
            client_id=client_id,
            state=TunnelState.ACTIVE.value,
        )

        if proto in ("http", "https"):
            subdomain = tunnel_req.get("subdomain", "") or generate_subdomain()
            if subdomain in self._subdomain_map:
                raise ValueError(f"Subdomain '{subdomain}' is already in use")

            tunnel.subdomain = subdomain
            http_port = self.config.get("server", {}).get("http_port", 8080)
            tunnel.public_url = f"http://{subdomain}.{base_domain}:{http_port}"
            tunnel.remote_port = http_port
            self._subdomain_map[subdomain] = tunnel_id

        elif proto == "tcp":
            remote_port = tunnel_req.get("remote_port", 0)
            if remote_port == 0:
                remote_port = self._allocate_tcp_port()
            elif remote_port in self._used_tcp_ports:
                raise ValueError(f"TCP port {remote_port} is already in use")
            elif not (self._tcp_port_min <= remote_port <= self._tcp_port_max):
                raise ValueError(f"TCP port must be in range {self._tcp_port_min}-{self._tcp_port_max}")

            tunnel.remote_port = remote_port
            bind_addr = self.config.get("server", {}).get("bind_addr", "0.0.0.0")
            tunnel.public_url = f"tcp://{bind_addr}:{remote_port}"
            self._tcp_port_map[remote_port] = tunnel_id
            self._used_tcp_ports.add(remote_port)

        self._tunnels[tunnel_id] = tunnel
        self._tunnel_to_client[tunnel_id] = client_id
        session.tunnels[tunnel_id] = tunnel

        logger.info(f"Tunnel created: {tunnel_id} ({proto}) -> {tunnel.public_url}")
        return tunnel

    def _remove_tunnel(self, tunnel_id: str) -> None:
        """Remove a tunnel and clean up mappings."""
        tunnel = self._tunnels.pop(tunnel_id, None)
        if not tunnel:
            return

        self._tunnel_to_client.pop(tunnel_id, None)

        if tunnel.subdomain:
            self._subdomain_map.pop(tunnel.subdomain, None)

        if tunnel.proto == "tcp" and tunnel.remote_port:
            self._tcp_port_map.pop(tunnel.remote_port, None)
            self._used_tcp_ports.discard(tunnel.remote_port)

        # Clean up client reference
        client = self._clients.get(tunnel.client_id)
        if client:
            client.tunnels.pop(tunnel_id, None)

        tunnel.state = TunnelState.CLOSED.value
        logger.info(f"Tunnel removed: {tunnel_id}")

    async def close_tunnel(self, tunnel_id: str, reason: str = "") -> None:
        """Close a tunnel."""
        self._remove_tunnel(tunnel_id)

    def get_tunnel(self, tunnel_id: str) -> Optional[TunnelInfo]:
        return self._tunnels.get(tunnel_id)

    def get_tunnel_by_subdomain(self, subdomain: str) -> Optional[TunnelInfo]:
        tunnel_id = self._subdomain_map.get(subdomain)
        if tunnel_id:
            return self._tunnels.get(tunnel_id)
        return None

    def get_tunnel_by_tcp_port(self, port: int) -> Optional[TunnelInfo]:
        tunnel_id = self._tcp_port_map.get(port)
        if tunnel_id:
            return self._tunnels.get(tunnel_id)
        return None

    def _allocate_tcp_port(self) -> int:
        """Find an available TCP port in the configured range."""
        for port in range(self._tcp_port_min, self._tcp_port_max + 1):
            if port not in self._used_tcp_ports:
                return port
        raise ValueError("No TCP ports available")

    # ─── Connection Management ────────────────────────────────────────────

    def register_connection(self, conn: ConnectionInfo, writer: asyncio.StreamWriter = None) -> None:
        self._connections[conn.conn_id] = conn
        if writer:
            self._conn_writers[conn.conn_id] = writer
        tunnel = self._tunnels.get(conn.tunnel_id)
        if tunnel:
            tunnel.active_connections += 1
            tunnel.total_connections += 1

    def unregister_connection(self, conn_id: str) -> None:
        conn = self._connections.pop(conn_id, None)
        self._conn_writers.pop(conn_id, None)
        if conn:
            tunnel = self._tunnels.get(conn.tunnel_id)
            if tunnel:
                tunnel.active_connections = max(0, tunnel.active_connections - 1)

    def get_connection_writer(self, conn_id: str) -> Optional[asyncio.StreamWriter]:
        return self._conn_writers.get(conn_id)

    # ─── Request Logging ──────────────────────────────────────────────────

    def log_request(self, log: RequestLog) -> None:
        self._request_logs.append(log)
        if len(self._request_logs) > self._max_logs:
            self._request_logs = self._request_logs[-self._max_logs:]

    def get_request_logs(self, tunnel_id: str = "", limit: int = 50) -> list[dict]:
        logs = self._request_logs
        if tunnel_id:
            logs = [l for l in logs if l.tunnel_id == tunnel_id]
        return [l.to_dict() for l in logs[-limit:]]

    # ─── Stats / Dashboard ────────────────────────────────────────────────

    def get_stats(self) -> dict:
        """Get overall server statistics."""
        total_bytes_in = sum(t.bytes_in for t in self._tunnels.values())
        total_bytes_out = sum(t.bytes_out for t in self._tunnels.values())
        return {
            "clients": len(self._clients),
            "tunnels": len(self._tunnels),
            "active_connections": sum(t.active_connections for t in self._tunnels.values()),
            "total_connections": sum(t.total_connections for t in self._tunnels.values()),
            "bytes_in": total_bytes_in,
            "bytes_out": total_bytes_out,
        }

    def get_all_tunnels(self) -> list[dict]:
        return [t.to_dict() for t in self._tunnels.values()]

    def get_all_clients(self) -> list[dict]:
        return [
            {
                "client_id": s.client_id,
                "connected_at": s.connected_at,
                "tunnels": len(s.tunnels),
                "alive": s.is_alive,
                "client_info": s.client_info,
            }
            for s in self._clients.values()
        ]
