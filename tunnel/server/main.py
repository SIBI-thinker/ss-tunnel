"""
SS-Tunnel Server - Main Entry Point
Orchestrates all server components: relay, HTTP handler, TCP handler, dashboard.
"""

import asyncio
import signal
import sys
import logging
from pathlib import Path

import click
import yaml

from ..common import setup_logging, BANNER
from .manager import TunnelManager
from .auth import Authenticator
from .relay import Relay
from .http_handler import HTTPHandler
from .tcp_handler import TCPHandler
from .dashboard import Dashboard

logger = logging.getLogger("ss-tunnel")


class SSServer:
    """Main SS-Tunnel Server orchestrator."""

    def __init__(self, config: dict):
        self.config = config
        self.manager = TunnelManager(config)
        self.auth = Authenticator(config)
        self.tcp_handler = TCPHandler(self.manager, config)
        self.relay = Relay(self.manager, self.auth, self.tcp_handler, config)
        self.http_handler = HTTPHandler(self.manager, config)
        self.dashboard = Dashboard(self.manager, config)
        self._running = False

    async def start(self) -> None:
        """Start all server components."""
        self._running = True

        # Start components in parallel
        await asyncio.gather(
            self.relay.start(),
            self.http_handler.start(),
            self.dashboard.start(),
        )

        control_port = self.config.get("server", {}).get("control_port", 4443)
        http_port = self.config.get("server", {}).get("http_port", 8080)
        dash_port = self.config.get("dashboard", {}).get("port", 4444)

        logger.info("=" * 60)
        logger.info("  SS-Tunnel Server is RUNNING")
        logger.info(f"  Control Plane : port {control_port}")
        logger.info(f"  HTTP Traffic  : port {http_port}")
        logger.info(f"  Dashboard     : http://localhost:{dash_port}")
        logger.info("=" * 60)

    async def stop(self) -> None:
        """Gracefully stop all components."""
        self._running = False
        logger.info("Shutting down...")

        await asyncio.gather(
            self.relay.stop(),
            self.http_handler.stop(),
            self.tcp_handler.stop_all(),
            self.dashboard.stop(),
            return_exceptions=True,
        )
        logger.info("Server stopped.")

    async def run_forever(self) -> None:
        """Run the server until interrupted."""
        await self.start()

        stop_event = asyncio.Event()

        def _signal_handler():
            stop_event.set()

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _signal_handler)
            except NotImplementedError:
                # Windows doesn't support add_signal_handler
                pass

        try:
            await stop_event.wait()
        except (KeyboardInterrupt, SystemExit):
            pass
        finally:
            await self.stop()


def load_config(config_path: str) -> dict:
    """Load server configuration from YAML file."""
    path = Path(config_path)
    if path.exists():
        with open(path) as f:
            return yaml.safe_load(f) or {}
    else:
        logger.warning(f"Config file not found: {config_path}, using defaults")
        return {}


@click.command("ss-server")
@click.option("--config", "-c", default="config/server.yaml", help="Config file path")
@click.option("--port", "-p", type=int, default=None, help="Control port override")
@click.option("--http-port", type=int, default=None, help="HTTP port override")
@click.option("--log-level", type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"]), default=None)
def cli(config, port, http_port, log_level):
    """Start the SS-Tunnel server."""
    from rich.console import Console
    console = Console()
    console.print(BANNER, style="bold cyan")

    # Load config
    cfg = load_config(config)

    # Apply CLI overrides
    if port:
        cfg.setdefault("server", {})["control_port"] = port
    if http_port:
        cfg.setdefault("server", {})["http_port"] = http_port
    if log_level:
        cfg.setdefault("logging", {})["level"] = log_level

    # Setup logging
    log_cfg = cfg.get("logging", {})
    setup_logging(log_cfg.get("level", "INFO"), log_cfg.get("file", ""))

    # Run
    server = SSServer(cfg)

    try:
        asyncio.run(server.run_forever())
    except KeyboardInterrupt:
        console.print("\n[yellow]Server stopped.[/yellow]")


def main():
    cli()


if __name__ == "__main__":
    main()
