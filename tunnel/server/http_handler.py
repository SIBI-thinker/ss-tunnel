"""
SS-Tunnel Server - HTTP Tunnel Handler
Handles incoming HTTP requests and routes them through tunnels to clients.
"""

import asyncio
import time
import logging
from typing import Optional

from ..common import generate_id, ConnectionInfo, RequestLog
from ..protocol import (
    Message, MessageType, encode_message,
    make_conn_open, make_conn_close, make_data,
    send_message, read_message,
)
from .manager import TunnelManager

logger = logging.getLogger("ss-tunnel")


class HTTPHandler:
    """
    Handles incoming HTTP connections destined for HTTP tunnels.
    Routes based on Host header -> subdomain -> tunnel -> client.
    """

    def __init__(self, manager: TunnelManager, config: dict):
        self.manager = manager
        self.config = config
        self._server: Optional[asyncio.Server] = None
        self._base_domain = config.get("server", {}).get("base_domain", "tunnel.local")

    async def start(self) -> None:
        """Start the HTTP listener."""
        port = self.config.get("server", {}).get("http_port", 8080)
        bind = self.config.get("server", {}).get("bind_addr", "0.0.0.0")

        self._server = await asyncio.start_server(
            self._handle_connection, bind, port
        )
        logger.info(f"HTTP handler listening on {bind}:{port}")

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle an incoming HTTP connection."""
        conn_id = generate_id("conn-")
        peer = writer.get_extra_info("peername")
        client_addr = f"{peer[0]}:{peer[1]}" if peer else "unknown"

        try:
            # Read the HTTP request headers to extract Host
            request_data = await asyncio.wait_for(
                self._read_http_request(reader), timeout=30
            )

            if not request_data:
                writer.close()
                return

            raw_request, method, path, host = request_data

            # Extract subdomain from host
            subdomain = self._extract_subdomain(host)
            if not subdomain:
                await self._send_error_response(writer, 404, "No tunnel found")
                return

            # Find tunnel
            tunnel = self.manager.get_tunnel_by_subdomain(subdomain)
            if not tunnel:
                await self._send_error_response(
                    writer, 404, f"Tunnel not found for subdomain: {subdomain}"
                )
                return

            # Find client
            client = self.manager.get_client_for_tunnel(tunnel.tunnel_id)
            if not client or not client.is_alive:
                await self._send_error_response(writer, 502, "Tunnel offline")
                return

            # Register connection
            conn_info = ConnectionInfo(
                conn_id=conn_id,
                tunnel_id=tunnel.tunnel_id,
                client_addr=client_addr,
            )
            self.manager.register_connection(conn_info, writer)

            # Log request
            start_time = time.time()
            req_log = RequestLog(
                tunnel_id=tunnel.tunnel_id,
                method=method,
                path=path,
                client_ip=client_addr,
                request_size=len(raw_request),
            )

            # Tell client about new connection
            await send_message(client.writer, make_conn_open(
                conn_id, tunnel.tunnel_id, client_addr
            ))

            # Send the HTTP request data to client
            await send_message(client.writer, make_data(
                conn_id, tunnel.tunnel_id, raw_request
            ))

            # Update stats
            tunnel.bytes_in += len(raw_request)

            # Continue reading from the public client and forwarding to tunnel client
            # Also read any remaining body data
            try:
                while True:
                    chunk = await asyncio.wait_for(reader.read(65536), timeout=60)
                    if not chunk:
                        break
                    await send_message(client.writer, make_data(
                        conn_id, tunnel.tunnel_id, chunk
                    ))
                    tunnel.bytes_in += len(chunk)
            except (asyncio.TimeoutError, ConnectionError):
                pass

            # Notify connection closed
            await send_message(client.writer, make_conn_close(conn_id, tunnel.tunnel_id))

            # Update request log
            req_log.duration_ms = (time.time() - start_time) * 1000
            self.manager.log_request(req_log)

        except asyncio.TimeoutError:
            logger.debug(f"HTTP connection timeout: {conn_id}")
        except Exception as e:
            logger.error(f"HTTP handler error [{conn_id}]: {e}")
        finally:
            self.manager.unregister_connection(conn_id)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _read_http_request(self, reader: asyncio.StreamReader):
        """Read HTTP request headers and return (raw_bytes, method, path, host)."""
        data = b""
        host = ""
        method = ""
        path = ""

        while True:
            line = await reader.readline()
            if not line:
                return None
            data += line

            decoded = line.decode("utf-8", errors="ignore").strip()

            # Parse request line
            if not method and " " in decoded:
                parts = decoded.split(" ")
                if len(parts) >= 2:
                    method = parts[0]
                    path = parts[1]

            # Parse Host header
            if decoded.lower().startswith("host:"):
                host = decoded[5:].strip()
                # Remove port if present
                if ":" in host:
                    host = host.split(":")[0]

            # End of headers
            if line == b"\r\n" or line == b"\n":
                break

        if not host:
            return None

        return data, method, path, host

    def _extract_subdomain(self, host: str) -> str:
        """Extract subdomain from Host header."""
        # e.g., "abc.tunnel.local" -> "abc"
        if host.endswith(self._base_domain):
            prefix = host[: -(len(self._base_domain) + 1)]  # remove ".tunnel.local"
            if prefix and "." not in prefix:
                return prefix
        # Also support direct subdomain matching
        parts = host.split(".")
        if len(parts) >= 2:
            return parts[0]
        return ""

    async def _send_error_response(self, writer: asyncio.StreamWriter, status: int, message: str):
        """Send an HTTP error response."""
        body = f"""<!DOCTYPE html>
<html>
<head><title>SS-Tunnel - {status}</title>
<style>
body {{ font-family: -apple-system, sans-serif; display: flex; justify-content: center;
       align-items: center; min-height: 100vh; margin: 0; background: #0a0a0a; color: #fff; }}
.container {{ text-align: center; padding: 2rem; }}
h1 {{ font-size: 4rem; margin: 0; color: #ff4444; }}
p {{ color: #888; font-size: 1.2rem; }}
.brand {{ color: #00d4ff; font-weight: bold; }}
</style></head>
<body>
<div class="container">
<h1>{status}</h1>
<p>{message}</p>
<p class="brand">SS-Tunnel</p>
</div>
</body>
</html>"""

        response = (
            f"HTTP/1.1 {status} Error\r\n"
            f"Content-Type: text/html\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n"
            f"Server: SS-Tunnel/1.0\r\n"
            f"\r\n"
            f"{body}"
        )
        writer.write(response.encode())
        await writer.drain()
        writer.close()
