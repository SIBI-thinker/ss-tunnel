"""
SS-Tunnel Server - Authentication Handler
Validates client tokens and manages authentication.
"""

import logging
from ..crypto import constant_time_compare, hash_token

logger = logging.getLogger("ss-tunnel")


class Authenticator:
    """Handles client authentication."""

    def __init__(self, config: dict):
        auth_config = config.get("auth", {})
        self.enabled = auth_config.get("enabled", True)
        self._valid_tokens: set[str] = set()

        # Load tokens
        for token in auth_config.get("tokens", []):
            self._valid_tokens.add(token)

        logger.info(
            f"Auth {'enabled' if self.enabled else 'disabled'} "
            f"({len(self._valid_tokens)} tokens loaded)"
        )

    def validate_token(self, token: str) -> bool:
        """Validate an authentication token."""
        if not self.enabled:
            return True

        # Check against all valid tokens using constant-time comparison
        for valid_token in self._valid_tokens:
            if constant_time_compare(token, valid_token):
                return True

        logger.warning(f"Authentication failed for token: {token[:8]}...")
        return False

    def add_token(self, token: str) -> None:
        """Add a new valid token."""
        self._valid_tokens.add(token)
        logger.info(f"Token added: {token[:8]}...")

    def remove_token(self, token: str) -> None:
        """Remove a valid token."""
        self._valid_tokens.discard(token)
        logger.info(f"Token removed: {token[:8]}...")
