"""
SS-Tunnel Server - TCP Tunnel Handler
Handles raw TCP tunnel connections on dynamically allocated ports.
"""

import asyncio
import logging
from typing import Optional

from ..common import generate_id, ConnectionInfo
from ..protocol import (
    send_message, make_conn_open, make_conn_close, make_data,
)
from .manager import TunnelManager

logger = logging.getLogger("ss-tunnel")


class TCPHandler:
    """
    Manages TCP tunnel listeners.
    For each TCP tunnel, a dedicated port is opened. Incoming connections
    on that port are forwarded to the tunnel client.
    """

    def __init__(self, manager: TunnelManager, config: dict):
        self.manager = manager
        self.config = config
        self._servers: dict[int, asyncio.Server] = {}  # port -> server

    async def start_listener(self, port: int, tunnel_id: str) -> None:
        """Start a TCP listener for a tunnel on a specific port."""
        bind = self.config.get("server", {}).get("bind_addr", "0.0.0.0")

        server = await asyncio.start_server(
            lambda r, w: self._handle_connection(r, w, tunnel_id),
            bind, port,
        )
        self._servers[port] = server
        logger.info(f"TCP listener started on {bind}:{port} for tunnel {tunnel_id}")

    async def stop_listener(self, port: int) -> None:
        """Stop a TCP listener."""
        server = self._servers.pop(port, None)
        if server:
            server.close()
            await server.wait_closed()
            logger.info(f"TCP listener stopped on port {port}")

    async def stop_all(self) -> None:
        """Stop all TCP listeners."""
        for port in list(self._servers.keys()):
            await self.stop_listener(port)

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        tunnel_id: str,
    ) -> None:
        """Handle an incoming TCP connection on a tunnel port."""
        conn_id = generate_id("tcp-")
        peer = writer.get_extra_info("peername")
        client_addr = f"{peer[0]}:{peer[1]}" if peer else "unknown"

        logger.debug(f"TCP connection {conn_id} from {client_addr} for tunnel {tunnel_id}")

        try:
            tunnel = self.manager.get_tunnel(tunnel_id)
            if not tunnel:
                logger.warning(f"TCP connection to non-existent tunnel: {tunnel_id}")
                writer.close()
                return

            client = self.manager.get_client_for_tunnel(tunnel_id)
            if not client or not client.is_alive:
                logger.warning(f"TCP connection to offline tunnel: {tunnel_id}")
                writer.close()
                return

            # Register connection
            conn_info = ConnectionInfo(
                conn_id=conn_id,
                tunnel_id=tunnel_id,
                client_addr=client_addr,
            )
            self.manager.register_connection(conn_info, writer)

            # Notify client of new connection
            await send_message(client.writer, make_conn_open(
                conn_id, tunnel_id, client_addr
            ))

            # Forward data from public connection to tunnel client
            try:
                while True:
                    data = await reader.read(65536)
                    if not data:
                        break
                    await send_message(client.writer, make_data(
                        conn_id, tunnel_id, data
                    ))
                    tunnel.bytes_in += len(data)
            except (ConnectionError, asyncio.CancelledError):
                pass

            # Notify connection closed
            try:
                await send_message(client.writer, make_conn_close(conn_id, tunnel_id))
            except Exception:
                pass

        except Exception as e:
            logger.error(f"TCP handler error [{conn_id}]: {e}")
        finally:
            self.manager.unregister_connection(conn_id)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
