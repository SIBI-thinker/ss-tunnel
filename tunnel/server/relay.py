"""
SS-Tunnel Server - Connection Relay (Control Plane)
Handles client control connections, authentication, tunnel creation,
heartbeat, and bidirectional data relay.
"""

import asyncio
import time
import logging
from typing import Optional

from ..common import (
    generate_id, TunnelInfo, HEARTBEAT_INTERVAL, HEARTBEAT_TIMEOUT,
    get_system_info, MessageType,
)
from ..protocol import (
    Message, read_message, send_message, encode_message,
    make_auth_resp, make_tunnel_resp, make_heartbeat, make_heartbeat_ack,
    make_error, make_conn_close, make_data,
)
from .manager import TunnelManager, ClientSession
from .auth import Authenticator
from .tcp_handler import TCPHandler

logger = logging.getLogger("ss-tunnel")


class Relay:
    """
    The main control plane relay server.
    Accepts client connections, handles authentication,
    manages tunnels, and relays data.
    """

    def __init__(self, manager: TunnelManager, auth: Authenticator,
                 tcp_handler: TCPHandler, config: dict):
        self.manager = manager
        self.auth = auth
        self.tcp_handler = tcp_handler
        self.config = config
        self._server: Optional[asyncio.Server] = None
        self._running = False

    async def start(self) -> None:
        """Start the control plane server."""
        bind = self.config.get("server", {}).get("bind_addr", "0.0.0.0")
        port = self.config.get("server", {}).get("control_port", 4443)

        ssl_ctx = None
        tls_config = self.config.get("tls", {})
        if tls_config.get("enabled"):
            from ..crypto import create_server_ssl_context
            ssl_ctx = create_server_ssl_context(
                tls_config["cert_file"], tls_config["key_file"]
            )

        self._server = await asyncio.start_server(
            self._handle_client, bind, port, ssl=ssl_ctx
        )
        self._running = True
        logger.info(f"Control plane listening on {bind}:{port}" +
                     (" (TLS)" if ssl_ctx else ""))

    async def stop(self) -> None:
        self._running = False
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle a new client control connection."""
        peer = writer.get_extra_info("peername")
        peer_addr = f"{peer[0]}:{peer[1]}" if peer else "unknown"
        client_id = generate_id("client-")
        session = ClientSession(client_id, reader, writer)

        logger.info(f"New connection from {peer_addr}")

        try:
            # Step 1: Authentication
            if not await self._authenticate(session):
                writer.close()
                return

            # Register client
            self.manager.register_client(session)

            # Step 2: Start heartbeat task
            heartbeat_task = asyncio.create_task(self._heartbeat_loop(session))

            # Step 3: Message processing loop
            try:
                await self._message_loop(session)
            finally:
                heartbeat_task.cancel()
                try:
                    await heartbeat_task
                except asyncio.CancelledError:
                    pass

        except Exception as e:
            logger.error(f"Client handler error [{client_id}]: {e}")
        finally:
            # Cleanup
            tunnel_ids = self.manager.unregister_client(client_id)
            for tid in tunnel_ids:
                tunnel = self.manager.get_tunnel(tid)
                if tunnel and tunnel.proto == "tcp" and tunnel.remote_port:
                    await self.tcp_handler.stop_listener(tunnel.remote_port)

            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

            logger.info(f"Client disconnected: {client_id} ({peer_addr})")

    async def _authenticate(self, session: ClientSession) -> bool:
        """Handle authentication handshake."""
        try:
            msg = await asyncio.wait_for(read_message(session.reader), timeout=30)
            if not msg or msg.msg_type != MessageType.AUTH_REQ:
                await send_message(session.writer, make_auth_resp(
                    False, error="Expected AUTH_REQ"
                ))
                return False

            token = msg.payload.get("token", "")
            if not self.auth.validate_token(token):
                await send_message(session.writer, make_auth_resp(
                    False, error="Invalid authentication token"
                ))
                return False

            session.authenticated = True
            session.client_info = msg.payload.get("client_info", {})

            await send_message(session.writer, make_auth_resp(
                True, client_id=session.client_id
            ))
            logger.info(f"Client authenticated: {session.client_id}")
            return True

        except asyncio.TimeoutError:
            logger.warning("Authentication timeout")
            return False

    async def _heartbeat_loop(self, session: ClientSession) -> None:
        """Send periodic heartbeats to keep connection alive."""
        while self._running and session.is_alive:
            try:
                await asyncio.sleep(HEARTBEAT_INTERVAL)
                await send_message(session.writer, make_heartbeat())
            except (ConnectionError, asyncio.CancelledError):
                break
            except Exception as e:
                logger.debug(f"Heartbeat error: {e}")
                break

    async def _message_loop(self, session: ClientSession) -> None:
        """Process incoming messages from a client."""
        while self._running:
            try:
                msg = await asyncio.wait_for(
                    read_message(session.reader), timeout=HEARTBEAT_TIMEOUT
                )
            except asyncio.TimeoutError:
                logger.warning(f"Client timeout: {session.client_id}")
                break

            if msg is None:
                break

            session.last_heartbeat = time.time()

            try:
                await self._process_message(session, msg)
            except Exception as e:
                logger.error(f"Message processing error: {e}")
                await send_message(session.writer, make_error(
                    "INTERNAL_ERROR", str(e)
                ))

    async def _process_message(self, session: ClientSession, msg: Message) -> None:
        """Route a message to the appropriate handler."""
        match msg.msg_type:
            case MessageType.HEARTBEAT_ACK:
                session.last_heartbeat = time.time()

            case MessageType.HEARTBEAT:
                await send_message(session.writer, make_heartbeat_ack())

            case MessageType.TUNNEL_REQ:
                await self._handle_tunnel_req(session, msg)

            case MessageType.TUNNEL_CLOSE:
                await self._handle_tunnel_close(session, msg)

            case MessageType.DATA:
                await self._handle_data(session, msg)

            case MessageType.CONN_CLOSE:
                await self._handle_conn_close(session, msg)

            case _:
                logger.warning(f"Unexpected message type: {msg.msg_type}")

    async def _handle_tunnel_req(self, session: ClientSession, msg: Message) -> None:
        """Handle a tunnel creation request from client."""
        try:
            tunnel_req = msg.payload.get("tunnel", {})
            tunnel = await self.manager.create_tunnel(session.client_id, tunnel_req)

            # If TCP tunnel, start a listener
            if tunnel.proto == "tcp":
                await self.tcp_handler.start_listener(tunnel.remote_port, tunnel.tunnel_id)

            await send_message(session.writer, make_tunnel_resp(
                True, tunnel.to_dict()
            ))

        except ValueError as e:
            await send_message(session.writer, make_tunnel_resp(
                False, error=str(e)
            ))

    async def _handle_tunnel_close(self, session: ClientSession, msg: Message) -> None:
        """Handle tunnel close request."""
        tunnel_id = msg.payload.get("tunnel_id", "")
        tunnel = self.manager.get_tunnel(tunnel_id)

        if tunnel and tunnel.proto == "tcp" and tunnel.remote_port:
            await self.tcp_handler.stop_listener(tunnel.remote_port)

        await self.manager.close_tunnel(tunnel_id, msg.payload.get("reason", ""))

    async def _handle_data(self, session: ClientSession, msg: Message) -> None:
        """Handle data from client (response data going back to public connection)."""
        conn_id = msg.payload.get("conn_id", "")
        tunnel_id = msg.payload.get("tunnel_id", "")

        writer = self.manager.get_connection_writer(conn_id)
        if writer and msg.data:
            try:
                writer.write(msg.data)
                await writer.drain()

                tunnel = self.manager.get_tunnel(tunnel_id)
                if tunnel:
                    tunnel.bytes_out += len(msg.data)
            except ConnectionError:
                self.manager.unregister_connection(conn_id)

    async def _handle_conn_close(self, session: ClientSession, msg: Message) -> None:
        """Handle connection close from client side."""
        conn_id = msg.payload.get("conn_id", "")
        writer = self.manager.get_connection_writer(conn_id)
        if writer:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        self.manager.unregister_connection(conn_id)
