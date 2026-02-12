"""
SS-Tunnel Client - Tunnel Connection
Core client logic: connects to server, authenticates, creates tunnels,
and handles bidirectional data relay.
"""

import asyncio
import time
import logging
from typing import Optional

from ..common import (
    TunnelInfo, MessageType, HEARTBEAT_INTERVAL, HEARTBEAT_TIMEOUT,
    get_system_info, generate_id,
)
from ..protocol import (
    Message, read_message, send_message,
    make_auth_req, make_tunnel_req, make_data, make_conn_close,
    make_heartbeat_ack, make_tunnel_close,
)
from .local_proxy import LocalProxy

logger = logging.getLogger("ss-tunnel")


class TunnelClient:
    """
    Core tunnel client.
    Maintains a persistent control connection to the server,
    creates tunnels, and relays data to/from local services.
    """

    def __init__(self, config: dict):
        self.config = config
        self.client_id: str = ""
        self.tunnels: dict[str, TunnelInfo] = {}
        self.local_proxy = LocalProxy()

        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._connected = False
        self._running = False
        self._write_lock = asyncio.Lock()

        # Tunnel config: map local port -> tunnel info
        self._tunnel_configs = config.get("tunnels", [])

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> bool:
        """Connect to the server and authenticate."""
        server_addr = self.config.get("client", {}).get("server_addr", "127.0.0.1")
        server_port = self.config.get("client", {}).get("server_port", 4443)

        ssl_ctx = None
        tls_config = self.config.get("tls", {})
        if tls_config.get("enabled"):
            from ..crypto import create_client_ssl_context
            ssl_ctx = create_client_ssl_context(
                verify=tls_config.get("verify", True),
                ca_file=tls_config.get("ca_file", ""),
            )

        try:
            logger.info(f"Connecting to {server_addr}:{server_port}...")
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(server_addr, server_port, ssl=ssl_ctx),
                timeout=15,
            )
        except asyncio.TimeoutError:
            logger.error("Connection timeout")
            return False
        except ConnectionRefusedError:
            logger.error(f"Connection refused: {server_addr}:{server_port}")
            return False
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            return False

        # Authenticate
        token = self.config.get("client", {}).get("auth_token", "")
        await send_message(self._writer, make_auth_req(token, get_system_info()))

        try:
            resp = await asyncio.wait_for(read_message(self._reader), timeout=15)
        except asyncio.TimeoutError:
            logger.error("Authentication timeout")
            return False

        if not resp or resp.msg_type != MessageType.AUTH_RESP:
            logger.error("Unexpected response during authentication")
            return False

        if not resp.payload.get("success"):
            logger.error(f"Authentication failed: {resp.payload.get('error', 'Unknown error')}")
            return False

        self.client_id = resp.payload.get("client_id", "")
        self._connected = True
        logger.info(f"Authenticated as {self.client_id}")

        return True

    async def create_tunnels(self) -> list[TunnelInfo]:
        """Create all configured tunnels."""
        created = []

        for tc in self._tunnel_configs:
            try:
                tunnel = await self._create_tunnel(tc)
                if tunnel:
                    created.append(tunnel)
            except Exception as e:
                logger.error(f"Failed to create tunnel '{tc.get('name', '')}': {e}")

        return created

    async def _create_tunnel(self, tunnel_config: dict) -> Optional[TunnelInfo]:
        """Create a single tunnel."""
        req = {
            "name": tunnel_config.get("name", ""),
            "proto": tunnel_config.get("proto", "http"),
            "local_addr": tunnel_config.get("local_addr", "127.0.0.1"),
            "local_port": tunnel_config.get("local_port", 0),
            "subdomain": tunnel_config.get("subdomain", ""),
            "remote_port": tunnel_config.get("remote_port", 0),
        }

        await send_message(self._writer, make_tunnel_req(req))

        resp = await asyncio.wait_for(read_message(self._reader), timeout=15)
        if not resp or resp.msg_type != MessageType.TUNNEL_RESP:
            logger.error("Unexpected response for tunnel request")
            return None

        if not resp.payload.get("success"):
            logger.error(f"Tunnel creation failed: {resp.payload.get('error')}")
            return None

        tunnel = TunnelInfo.from_dict(resp.payload.get("tunnel", {}))
        tunnel.local_addr = req["local_addr"]
        tunnel.local_port = req["local_port"]
        self.tunnels[tunnel.tunnel_id] = tunnel

        return tunnel

    async def run(self) -> None:
        """Main event loop: process messages from server."""
        self._running = True

        # Start heartbeat responder
        heartbeat_task = asyncio.create_task(self._heartbeat_loop())

        try:
            while self._running and self._connected:
                try:
                    msg = await asyncio.wait_for(
                        read_message(self._reader), timeout=HEARTBEAT_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    logger.warning("Server heartbeat timeout")
                    break

                if msg is None:
                    logger.warning("Server connection lost")
                    break

                try:
                    await self._process_message(msg)
                except Exception as e:
                    logger.error(f"Message processing error: {e}")

        except asyncio.CancelledError:
            pass
        finally:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
            self._connected = False

    async def _heartbeat_loop(self) -> None:
        """Respond to heartbeats."""
        # The server sends heartbeats; we respond in _process_message
        # This task is a safety net
        while self._running and self._connected:
            await asyncio.sleep(HEARTBEAT_INTERVAL)

    async def _process_message(self, msg: Message) -> None:
        """Route incoming messages."""
        match msg.msg_type:
            case MessageType.HEARTBEAT:
                async with self._write_lock:
                    await send_message(self._writer, make_heartbeat_ack())

            case MessageType.CONN_OPEN:
                await self._handle_conn_open(msg)

            case MessageType.DATA:
                await self._handle_data(msg)

            case MessageType.CONN_CLOSE:
                await self._handle_conn_close(msg)

            case MessageType.TUNNEL_CLOSE:
                tunnel_id = msg.payload.get("tunnel_id", "")
                self.tunnels.pop(tunnel_id, None)
                logger.warning(f"Tunnel closed by server: {tunnel_id}")

            case MessageType.ERROR:
                logger.error(f"Server error: {msg.payload.get('message', '')}")

            case _:
                logger.debug(f"Unhandled message type: {msg.msg_type}")

    async def _handle_conn_open(self, msg: Message) -> None:
        """Handle new incoming connection notification from server."""
        conn_id = msg.payload.get("conn_id", "")
        tunnel_id = msg.payload.get("tunnel_id", "")
        client_addr = msg.payload.get("client_addr", "")

        tunnel = self.tunnels.get(tunnel_id)
        if not tunnel:
            logger.warning(f"Connection for unknown tunnel: {tunnel_id}")
            return

        logger.debug(f"New connection: {conn_id} from {client_addr} -> "
                      f"{tunnel.local_addr}:{tunnel.local_port}")

        # Open local connection
        result = await self.local_proxy.open_connection(
            conn_id, tunnel.local_addr, tunnel.local_port
        )

        if not result:
            # Send 502 response for HTTP tunnels
            if tunnel.proto in ("http", "https"):
                error_resp = (
                    b"HTTP/1.1 502 Bad Gateway\r\n"
                    b"Content-Type: text/plain\r\n"
                    b"Content-Length: 32\r\n"
                    b"Connection: close\r\n\r\n"
                    b"Local service is not available.\n"
                )
                async with self._write_lock:
                    await send_message(self._writer, make_data(
                        conn_id, tunnel_id, error_resp
                    ))
                    await send_message(self._writer, make_conn_close(conn_id, tunnel_id))
            return

        # Start reading from local service and forwarding to server
        reader, _ = result
        task = asyncio.create_task(
            self._read_local_and_forward(conn_id, tunnel_id, reader)
        )
        self.local_proxy.register_read_task(conn_id, task)

    async def _handle_data(self, msg: Message) -> None:
        """Handle data from server (incoming request data)."""
        conn_id = msg.payload.get("conn_id", "")
        if msg.data:
            success = await self.local_proxy.send_data(conn_id, msg.data)
            if not success:
                logger.debug(f"Failed to send data to local: {conn_id}")

    async def _handle_conn_close(self, msg: Message) -> None:
        """Handle connection close from server."""
        conn_id = msg.payload.get("conn_id", "")
        await self.local_proxy.close_connection(conn_id)

    async def _read_local_and_forward(
        self, conn_id: str, tunnel_id: str, reader: asyncio.StreamReader
    ) -> None:
        """Read from local service and forward to server."""
        try:
            while self._connected:
                data = await reader.read(65536)
                if not data:
                    break

                async with self._write_lock:
                    await send_message(self._writer, make_data(
                        conn_id, tunnel_id, data
                    ))

        except (ConnectionError, asyncio.CancelledError):
            pass
        except Exception as e:
            logger.debug(f"Local read error [{conn_id}]: {e}")
        finally:
            # Notify server that connection is done
            try:
                async with self._write_lock:
                    await send_message(self._writer, make_conn_close(conn_id, tunnel_id))
            except Exception:
                pass
            await self.local_proxy.close_connection(conn_id)

    async def disconnect(self) -> None:
        """Disconnect from server."""
        self._running = False
        self._connected = False

        # Close all local connections
        await self.local_proxy.close_all()

        # Close tunnels
        if self._writer:
            for tid in list(self.tunnels.keys()):
                try:
                    await send_message(self._writer, make_tunnel_close(tid, "client disconnect"))
                except Exception:
                    pass

            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass

        self.tunnels.clear()
        logger.info("Disconnected")
