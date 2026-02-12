"""
SS-Tunnel Client - Local Service Proxy
Manages connections to local services and bidirectional data forwarding.
"""

import asyncio
import logging
from typing import Optional

logger = logging.getLogger("ss-tunnel")


class LocalProxy:
    """
    Manages connections to local services.
    When the server notifies of a new incoming connection, we open a connection
    to the local service and relay data bidirectionally.
    """

    def __init__(self):
        self._local_connections: dict[str, tuple[asyncio.StreamReader, asyncio.StreamWriter]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    async def open_connection(
        self, conn_id: str, local_addr: str, local_port: int
    ) -> Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
        """Open a connection to the local service."""
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(local_addr, local_port),
                timeout=10,
            )
            self._local_connections[conn_id] = (reader, writer)
            logger.debug(f"Local connection opened: {conn_id} -> {local_addr}:{local_port}")
            return reader, writer

        except asyncio.TimeoutError:
            logger.error(f"Timeout connecting to local service {local_addr}:{local_port}")
            return None
        except ConnectionRefusedError:
            logger.error(f"Connection refused: {local_addr}:{local_port} — is your service running?")
            return None
        except Exception as e:
            logger.error(f"Failed to connect to local service: {e}")
            return None

    async def send_data(self, conn_id: str, data: bytes) -> bool:
        """Send data to a local connection."""
        conn = self._local_connections.get(conn_id)
        if not conn:
            return False

        _, writer = conn
        try:
            writer.write(data)
            await writer.drain()
            return True
        except ConnectionError:
            await self.close_connection(conn_id)
            return False

    def get_reader(self, conn_id: str) -> Optional[asyncio.StreamReader]:
        """Get the reader for a local connection."""
        conn = self._local_connections.get(conn_id)
        return conn[0] if conn else None

    async def close_connection(self, conn_id: str) -> None:
        """Close a local connection."""
        conn = self._local_connections.pop(conn_id, None)
        if conn:
            _, writer = conn
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            logger.debug(f"Local connection closed: {conn_id}")

        task = self._tasks.pop(conn_id, None)
        if task and not task.done():
            task.cancel()

    def register_read_task(self, conn_id: str, task: asyncio.Task) -> None:
        """Register a background task for reading from local connection."""
        self._tasks[conn_id] = task

    async def close_all(self) -> None:
        """Close all local connections."""
        for conn_id in list(self._local_connections.keys()):
            await self.close_connection(conn_id)
