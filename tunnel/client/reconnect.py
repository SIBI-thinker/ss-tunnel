"""
SS-Tunnel Client - Auto Reconnection Handler
Implements exponential backoff reconnection logic.
"""

import asyncio
import logging
import time

logger = logging.getLogger("ss-tunnel")


class ReconnectHandler:
    """Handles automatic reconnection with exponential backoff."""

    def __init__(self, config: dict):
        rc = config.get("client", {}).get("reconnect", {})
        self.enabled = rc.get("enabled", True)
        self.max_retries = rc.get("max_retries", 0)  # 0 = infinite
        self.initial_delay = rc.get("initial_delay", 1)
        self.max_delay = rc.get("max_delay", 30)
        self.backoff_factor = rc.get("backoff_factor", 2)

        self._attempt = 0
        self._current_delay = self.initial_delay

    def reset(self) -> None:
        """Reset reconnection state after successful connection."""
        self._attempt = 0
        self._current_delay = self.initial_delay

    @property
    def should_retry(self) -> bool:
        """Check if we should attempt another reconnection."""
        if not self.enabled:
            return False
        if self.max_retries == 0:
            return True  # Infinite retries
        return self._attempt < self.max_retries

    async def wait(self) -> float:
        """Wait for the appropriate backoff duration. Returns wait time."""
        self._attempt += 1
        delay = self._current_delay

        logger.info(f"Reconnecting in {delay:.1f}s (attempt {self._attempt}"
                     f"{'/' + str(self.max_retries) if self.max_retries else ''})")

        await asyncio.sleep(delay)

        # Increase delay for next time
        self._current_delay = min(
            self._current_delay * self.backoff_factor,
            self.max_delay,
        )

        return delay

    @property
    def attempt(self) -> int:
        return self._attempt
