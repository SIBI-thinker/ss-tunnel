"""
SS-Tunnel Client - Main Entry Point
CLI interface for the tunnel client with rich terminal output.
"""

import asyncio
import sys
import logging
from pathlib import Path

import click
import yaml

from ..common import setup_logging, BANNER
from .tunnel import TunnelClient
from .reconnect import ReconnectHandler

logger = logging.getLogger("ss-tunnel")


def load_config(config_path: str) -> dict:
    """Load client configuration from YAML file."""
    path = Path(config_path)
    if path.exists():
        with open(path) as f:
            return yaml.safe_load(f) or {}
    return {}


async def run_client(config: dict) -> None:
    """Run the tunnel client with auto-reconnect."""
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel

    console = Console()
    reconnect = ReconnectHandler(config)
    first_run = True

    while True:
        client = TunnelClient(config)

        # Connect
        connected = await client.connect()
        if not connected:
            if reconnect.should_retry:
                await reconnect.wait()
                continue
            else:
                console.print("[red]Failed to connect. Exiting.[/red]")
                return

        reconnect.reset()

        # Create tunnels
        tunnels = await client.create_tunnels()

        if tunnels:
            # Display tunnel info
            table = Table(title="Active Tunnels", border_style="cyan", show_lines=True)
            table.add_column("Name", style="white bold")
            table.add_column("Protocol", style="yellow")
            table.add_column("Local", style="white")
            table.add_column("Public URL", style="green bold")

            for t in tunnels:
                table.add_row(
                    t.name or t.tunnel_id[:12],
                    t.proto.upper(),
                    f"{t.local_addr}:{t.local_port}",
                    t.public_url,
                )

            console.print()
            console.print(Panel(table, border_style="cyan", title="⚡ SS-Tunnel"))
            console.print()
            console.print("[dim]Press Ctrl+C to stop[/dim]")
            console.print()

            if first_run:
                base_domain = config.get("server", {}).get("base_domain", "tunnel.local")
                console.print(f"[dim]Tip: For HTTP tunnels, add to your hosts file:[/dim]")
                for t in tunnels:
                    if t.proto in ("http", "https") and t.subdomain:
                        server_addr = config.get("client", {}).get("server_addr", "127.0.0.1")
                        console.print(f"[dim]  {server_addr}  {t.subdomain}.{base_domain}[/dim]")
                console.print()
                first_run = False
        else:
            console.print("[yellow]Warning: No tunnels were created[/yellow]")

        # Run until disconnected
        try:
            await client.run()
        except (KeyboardInterrupt, asyncio.CancelledError):
            await client.disconnect()
            return

        await client.disconnect()

        # Auto-reconnect
        if reconnect.should_retry:
            console.print("[yellow]Connection lost. Reconnecting...[/yellow]")
            await reconnect.wait()
        else:
            console.print("[red]Connection lost. Max retries reached.[/red]")
            return


@click.command("ss-client")
@click.option("--config", "-c", default="config/client.yaml", help="Config file path")
@click.option("--server", "-s", default=None, help="Server address override")
@click.option("--port", "-p", type=int, default=None, help="Server port override")
@click.option("--token", "-t", default=None, help="Auth token override")
@click.option("--proto", type=click.Choice(["http", "tcp"]), default=None, help="Tunnel protocol")
@click.option("--local-port", "-l", type=int, default=None, help="Local port to tunnel")
@click.option("--subdomain", "-d", default=None, help="Custom subdomain")
@click.option("--log-level", type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"]), default=None)
def cli(config, server, port, token, proto, local_port, subdomain, log_level):
    """Start an SS-Tunnel client to expose local services."""
    from rich.console import Console
    console = Console()
    console.print(BANNER, style="bold cyan")

    # Load config
    cfg = load_config(config)

    # Apply CLI overrides
    if server:
        cfg.setdefault("client", {})["server_addr"] = server
    if port:
        cfg.setdefault("client", {})["server_port"] = port
    if token:
        cfg.setdefault("client", {})["auth_token"] = token
    if log_level:
        cfg.setdefault("logging", {})["level"] = log_level

    # CLI tunnel shorthand: --proto http --local-port 3000
    if local_port:
        tunnel_cfg = {
            "name": "cli-tunnel",
            "proto": proto or "http",
            "local_addr": "127.0.0.1",
            "local_port": local_port,
        }
        if subdomain:
            tunnel_cfg["subdomain"] = subdomain
        cfg["tunnels"] = [tunnel_cfg]

    # Setup logging
    log_cfg = cfg.get("logging", {})
    setup_logging(log_cfg.get("level", "INFO"), "")

    # Validate we have tunnels
    if not cfg.get("tunnels"):
        console.print("[red]Error: No tunnels configured![/red]")
        console.print("Use --local-port to specify a port, or configure tunnels in client.yaml")
        sys.exit(1)

    try:
        asyncio.run(run_client(cfg))
    except KeyboardInterrupt:
        console.print("\n[yellow]Client stopped.[/yellow]")


def main():
    cli()


if __name__ == "__main__":
    main()
