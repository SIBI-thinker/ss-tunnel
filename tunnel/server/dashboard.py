"""
SS-Tunnel Server - Web Dashboard
Real-time monitoring dashboard with REST API.
"""

import json
import time
import asyncio
import logging
from typing import Optional

from aiohttp import web

from ..common import format_bytes, format_duration, BANNER
from .manager import TunnelManager

logger = logging.getLogger("ss-tunnel")


class Dashboard:
    """Web dashboard and REST API for server monitoring."""

    def __init__(self, manager: TunnelManager, config: dict):
        self.manager = manager
        self.config = config
        self._app: Optional[web.Application] = None
        self._runner: Optional[web.AppRunner] = None
        self._start_time = time.time()

        dash_config = config.get("dashboard", {})
        self._username = dash_config.get("username", "admin")
        self._password = dash_config.get("password", "admin")

    async def start(self) -> None:
        """Start the dashboard web server."""
        dash_config = self.config.get("dashboard", {})
        if not dash_config.get("enabled", True):
            logger.info("Dashboard disabled")
            return

        port = dash_config.get("port", 4444)

        self._app = web.Application(middlewares=[self._auth_middleware])
        self._setup_routes()

        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", port)
        await site.start()
        logger.info(f"Dashboard available at http://0.0.0.0:{port}")

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()

    def _setup_routes(self) -> None:
        self._app.router.add_get("/", self._handle_dashboard)
        self._app.router.add_get("/api/stats", self._handle_stats)
        self._app.router.add_get("/api/tunnels", self._handle_tunnels)
        self._app.router.add_get("/api/clients", self._handle_clients)
        self._app.router.add_get("/api/requests", self._handle_requests)
        self._app.router.add_get("/api/requests/{tunnel_id}", self._handle_tunnel_requests)

    @web.middleware
    async def _auth_middleware(self, request: web.Request, handler):
        """Basic auth middleware for dashboard."""
        # Allow API endpoints without auth for now (add token auth in production)
        if request.path.startswith("/api/"):
            return await handler(request)

        auth = request.headers.get("Authorization", "")
        if auth:
            import base64
            try:
                scheme, credentials = auth.split(" ", 1)
                if scheme.lower() == "basic":
                    decoded = base64.b64decode(credentials).decode("utf-8")
                    username, password = decoded.split(":", 1)
                    if username == self._username and password == self._password:
                        return await handler(request)
            except Exception:
                pass

        return web.Response(
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="SS-Tunnel Dashboard"'},
            text="Authentication required",
        )

    async def _handle_dashboard(self, request: web.Request) -> web.Response:
        """Serve the dashboard HTML."""
        stats = self.manager.get_stats()
        uptime = time.time() - self._start_time

        html = self._generate_dashboard_html(stats, uptime)
        return web.Response(text=html, content_type="text/html")

    async def _handle_stats(self, request: web.Request) -> web.Response:
        stats = self.manager.get_stats()
        stats["uptime"] = time.time() - self._start_time
        return web.json_response(stats)

    async def _handle_tunnels(self, request: web.Request) -> web.Response:
        return web.json_response(self.manager.get_all_tunnels())

    async def _handle_clients(self, request: web.Request) -> web.Response:
        return web.json_response(self.manager.get_all_clients())

    async def _handle_requests(self, request: web.Request) -> web.Response:
        limit = int(request.query.get("limit", "50"))
        return web.json_response(self.manager.get_request_logs(limit=limit))

    async def _handle_tunnel_requests(self, request: web.Request) -> web.Response:
        tunnel_id = request.match_info["tunnel_id"]
        limit = int(request.query.get("limit", "50"))
        return web.json_response(self.manager.get_request_logs(tunnel_id, limit))

    def _generate_dashboard_html(self, stats: dict, uptime: float) -> str:
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SS-Tunnel Dashboard</title>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: 'SF Mono', 'Cascadia Code', monospace; background: #0a0a0f; color: #e0e0e0; }}
.header {{
    background: linear-gradient(135deg, #0f0f1a, #1a1a2e);
    border-bottom: 1px solid #2a2a4a;
    padding: 1.5rem 2rem;
    display: flex; justify-content: space-between; align-items: center;
}}
.header h1 {{ color: #00d4ff; font-size: 1.5rem; }}
.header .status {{ color: #00ff88; font-size: 0.9rem; }}
.container {{ max-width: 1400px; margin: 0 auto; padding: 2rem; }}
.stats-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 1rem; margin-bottom: 2rem;
}}
.stat-card {{
    background: linear-gradient(135deg, #12121f, #1a1a30);
    border: 1px solid #2a2a4a; border-radius: 12px;
    padding: 1.5rem; text-align: center;
    transition: transform 0.2s, border-color 0.2s;
}}
.stat-card:hover {{ transform: translateY(-2px); border-color: #00d4ff; }}
.stat-card .value {{ font-size: 2.5rem; font-weight: bold; color: #00d4ff; }}
.stat-card .label {{ color: #888; font-size: 0.85rem; margin-top: 0.5rem; text-transform: uppercase; }}
.section {{ margin-bottom: 2rem; }}
.section h2 {{ color: #00d4ff; font-size: 1.2rem; margin-bottom: 1rem;
    padding-bottom: 0.5rem; border-bottom: 1px solid #2a2a4a; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 0.75rem 1rem; text-align: left; border-bottom: 1px solid #1a1a2e; }}
th {{ color: #888; font-size: 0.8rem; text-transform: uppercase; background: #0f0f1a; }}
td {{ font-size: 0.9rem; }}
.badge {{
    display: inline-block; padding: 0.2rem 0.6rem; border-radius: 9999px;
    font-size: 0.75rem; font-weight: bold;
}}
.badge-active {{ background: #00ff8820; color: #00ff88; }}
.badge-http {{ background: #00d4ff20; color: #00d4ff; }}
.badge-tcp {{ background: #ff882020; color: #ff8820; }}
.url-link {{ color: #00d4ff; text-decoration: none; }}
.url-link:hover {{ text-decoration: underline; }}
#tunnels-body {{ color: #888; }}
.refresh-note {{ color: #555; font-size: 0.8rem; text-align: center; margin-top: 2rem; }}
</style>
</head>
<body>
<div class="header">
    <h1>⚡ SS-Tunnel Dashboard</h1>
    <div class="status">● Online — Uptime: {format_duration(uptime)}</div>
</div>
<div class="container">
    <div class="stats-grid">
        <div class="stat-card"><div class="value" id="s-clients">{stats['clients']}</div><div class="label">Connected Clients</div></div>
        <div class="stat-card"><div class="value" id="s-tunnels">{stats['tunnels']}</div><div class="label">Active Tunnels</div></div>
        <div class="stat-card"><div class="value" id="s-conns">{stats['active_connections']}</div><div class="label">Active Connections</div></div>
        <div class="stat-card"><div class="value" id="s-total">{stats['total_connections']}</div><div class="label">Total Connections</div></div>
        <div class="stat-card"><div class="value" id="s-in">{format_bytes(stats['bytes_in'])}</div><div class="label">Data In</div></div>
        <div class="stat-card"><div class="value" id="s-out">{format_bytes(stats['bytes_out'])}</div><div class="label">Data Out</div></div>
    </div>

    <div class="section">
        <h2>Active Tunnels</h2>
        <table>
            <thead><tr><th>ID</th><th>Name</th><th>Protocol</th><th>Public URL</th><th>Connections</th><th>Traffic</th><th>Status</th></tr></thead>
            <tbody id="tunnels-body"><tr><td colspan="7">Loading...</td></tr></tbody>
        </table>
    </div>

    <div class="section">
        <h2>Recent Requests</h2>
        <table>
            <thead><tr><th>Time</th><th>Method</th><th>Path</th><th>Status</th><th>Duration</th><th>Client IP</th></tr></thead>
            <tbody id="requests-body"><tr><td colspan="6">Loading...</td></tr></tbody>
        </table>
    </div>

    <p class="refresh-note">Auto-refreshes every 3 seconds</p>
</div>

<script>
function formatBytes(b) {{
    const units = ['B','KB','MB','GB'];
    let i = 0;
    while (b >= 1024 && i < units.length - 1) {{ b /= 1024; i++; }}
    return b.toFixed(1) + ' ' + units[i];
}}

async function refresh() {{
    try {{
        const [statsRes, tunnelsRes, reqsRes] = await Promise.all([
            fetch('/api/stats'), fetch('/api/tunnels'), fetch('/api/requests?limit=20')
        ]);
        const stats = await statsRes.json();
        const tunnels = await tunnelsRes.json();
        const reqs = await reqsRes.json();

        document.getElementById('s-clients').textContent = stats.clients;
        document.getElementById('s-tunnels').textContent = stats.tunnels;
        document.getElementById('s-conns').textContent = stats.active_connections;
        document.getElementById('s-total').textContent = stats.total_connections;
        document.getElementById('s-in').textContent = formatBytes(stats.bytes_in);
        document.getElementById('s-out').textContent = formatBytes(stats.bytes_out);

        const tbody = document.getElementById('tunnels-body');
        tbody.innerHTML = tunnels.length ? tunnels.map(t => `
            <tr>
                <td>${{t.tunnel_id.slice(0,12)}}</td>
                <td>${{t.name || '-'}}</td>
                <td><span class="badge badge-${{t.proto}}">${{t.proto.toUpperCase()}}</span></td>
                <td><a class="url-link" href="${{t.public_url}}" target="_blank">${{t.public_url}}</a></td>
                <td>${{t.active_connections}} / ${{t.total_connections}}</td>
                <td>${{formatBytes(t.bytes_in)}} ↓ / ${{formatBytes(t.bytes_out)}} ↑</td>
                <td><span class="badge badge-active">${{t.state}}</span></td>
            </tr>
        `).join('') : '<tr><td colspan="7" style="color:#555">No active tunnels</td></tr>';

        const reqBody = document.getElementById('requests-body');
        reqBody.innerHTML = reqs.length ? reqs.reverse().map(r => `
            <tr>
                <td>${{new Date(r.timestamp * 1000).toLocaleTimeString()}}</td>
                <td>${{r.method}}</td>
                <td>${{r.path}}</td>
                <td>${{r.status_code || '-'}}</td>
                <td>${{r.duration_ms.toFixed(0)}}ms</td>
                <td>${{r.client_ip}}</td>
            </tr>
        `).join('') : '<tr><td colspan="6" style="color:#555">No requests yet</td></tr>';
    }} catch(e) {{ console.error('Refresh error:', e); }}
}}

refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>"""
