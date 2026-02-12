# ⚡ SS-Tunnel — Advanced Secure Tunneling Software

A powerful, self-hosted alternative to ngrok. Expose your local services to the internet through secure tunnels with a real-time monitoring dashboard.

```
  ____  ____    _____                       _
 / ___||  _ \  |_   _|   _ _ __  _ __   ___| |
 \___ \| |_) |   | || | | | '_ \| '_ \ / _ \ |
  ___) |  __/    | || |_| | | | | | | |  __/ |
 |____/|_|       |_| \__,_|_| |_|_| |_|\___|_|
```

## 🚀 Features

| Feature               | Description                                                |
| --------------------- | ---------------------------------------------------------- |
| **HTTP Tunnels**      | Expose local web servers via subdomain-based routing       |
| **TCP Tunnels**       | Expose any TCP service (SSH, databases, game servers)      |
| **Custom Subdomains** | Choose your own subdomain or get one auto-generated        |
| **Web Dashboard**     | Real-time monitoring with traffic stats, request inspector |
| **Token Auth**        | Secure client authentication with token-based auth         |
| **TLS Support**       | Optional TLS encryption for the control channel            |
| **Auto Reconnect**    | Exponential backoff reconnection on connection loss        |
| **Binary Protocol**   | Custom high-performance binary+JSON wire protocol          |
| **Request Logging**   | Full HTTP request/response inspection                      |
| **Multi-Tunnel**      | Multiple tunnels per client connection                     |
| **Self-Signed Certs** | Built-in certificate generator for development             |
| **Rich CLI**          | Beautiful terminal output with colors and tables           |

## 📦 Installation

```bash
# Clone or navigate to the project
cd ss-tunnel

# Install dependencies
pip install -r requirements.txt

# Or install as a package
pip install -e .
```

## 🏁 Quick Start

### 1. Start the Server

```bash
# With default config
python ss-server.py

# With custom port
python ss-server.py --port 4443 --http-port 8080

# With debug logging
python ss-server.py --log-level DEBUG
```

### 2. Start a Client

```bash
# Expose a local web server on port 3000
python ss-client.py --local-port 3000

# With custom subdomain
python ss-client.py --local-port 3000 --subdomain myapp

# Expose a TCP service (e.g., SSH)
python ss-client.py --proto tcp --local-port 22

# With custom server address
python ss-client.py --server 1.2.3.4 --port 4443 --local-port 8000
```

### 3. Access Your Tunnel

For HTTP tunnels, add to your hosts file (`C:\Windows\System32\drivers\etc\hosts` on Windows, `/etc/hosts` on Linux/Mac):

```
127.0.0.1  myapp.tunnel.local
```

Then visit: `http://myapp.tunnel.local:8080`

### 4. Monitor via Dashboard

Open `http://localhost:4444` in your browser (default credentials: admin/admin).

## 🔧 Configuration

### Server Config (`config/server.yaml`)

```yaml
server:
  bind_addr: "0.0.0.0"
  control_port: 4443 # Client connection port
  http_port: 8080 # Public HTTP traffic
  tcp_port_range:
    min: 20000 # TCP tunnel port range
    max: 30000
  base_domain: "tunnel.local"

auth:
  enabled: true
  tokens:
    - "your-secret-token-here"

dashboard:
  enabled: true
  port: 4444
  username: "admin"
  password: "admin"

limits:
  max_tunnels_per_client: 10
  max_connections_per_tunnel: 100
```

### Client Config (`config/client.yaml`)

```yaml
client:
  server_addr: "127.0.0.1"
  server_port: 4443
  auth_token: "your-secret-token-here"
  reconnect:
    enabled: true
    max_retries: 0 # 0 = infinite
    initial_delay: 1
    max_delay: 30

tunnels:
  - name: "web"
    proto: "http"
    local_addr: "127.0.0.1"
    local_port: 3000
    subdomain: "myapp" # empty = auto-generated

  - name: "ssh"
    proto: "tcp"
    local_addr: "127.0.0.1"
    local_port: 22
    remote_port: 0 # 0 = auto-assigned
```

## 🔐 Authentication

Generate secure tokens:

```bash
python generate_token.py

# Generate multiple tokens
python generate_token.py 5
```

Add generated tokens to `config/server.yaml` and provide them to clients.

## 🏗 Architecture

```
┌──────────────────────────────────────────────────────────┐
│                    SS-Tunnel Server                       │
│                                                          │
│  ┌─────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │  Relay       │  │ HTTP Handler │  │ TCP Handler  │   │
│  │ (Control     │  │ (Port 8080)  │  │ (Dynamic     │   │
│  │  Plane)      │  │              │  │  Ports)      │   │
│  │  Port 4443   │  │  Subdomain   │  │              │   │
│  └──────┬───────┘  │  Routing     │  └──────────────┘   │
│         │          └──────────────┘                      │
│         │                                                │
│  ┌──────┴───────┐  ┌──────────────┐                     │
│  │  Tunnel      │  │  Dashboard   │                     │
│  │  Manager     │  │  Port 4444   │                     │
│  └──────────────┘  └──────────────┘                     │
└──────────────────────────────────────────────────────────┘
          │ Binary Protocol (TCP)
          │
┌─────────┴────────────────────────────────────────────────┐
│                    SS-Tunnel Client                       │
│                                                          │
│  ┌─────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │  Tunnel      │  │ Local Proxy  │  │ Reconnect    │   │
│  │  Client      │  │              │  │ Handler      │   │
│  └──────────────┘  └──────┬───────┘  └──────────────┘   │
└───────────────────────────┤──────────────────────────────┘
                            │
                    ┌───────┴───────┐
                    │ Local Service │
                    │ (your app)    │
                    └───────────────┘
```

## 📡 Wire Protocol

SS-Tunnel uses a custom binary+JSON hybrid protocol for efficiency:

```
┌──────────┬──────────┬──────────┬──────────────────┬─────────┐
│ Magic(2) │ Ver(1)   │ Type(1)  │ Payload Len(4)   │ Payload │
│ 0x53 0x54│          │          │ (big-endian)      │ (JSON)  │
└──────────┴──────────┴──────────┴──────────────────┴─────────┘
```

Message Types:

- `AUTH_REQ/RESP` — Authentication handshake
- `TUNNEL_REQ/RESP` — Tunnel creation
- `CONN_OPEN/CLOSE` — Connection lifecycle
- `DATA` — Binary data transfer
- `HEARTBEAT/ACK` — Keep-alive

## 🌐 Deploying to a VPS

For production use, deploy the server to a VPS with a public IP:

1. **Set up the server:**

   ```bash
   # On your VPS
   pip install -r requirements.txt
   python ss-server.py --port 4443 --http-port 80
   ```

2. **Configure DNS:** Point `*.tunnel.yourdomain.com` to your VPS IP

3. **Enable TLS:** Generate or use Let's Encrypt certificates:

   ```yaml
   tls:
     enabled: true
     cert_file: "/etc/letsencrypt/live/tunnel.yourdomain.com/fullchain.pem"
     key_file: "/etc/letsencrypt/live/tunnel.yourdomain.com/privkey.pem"
   ```

4. **Connect clients:**
   ```bash
   python ss-client.py --server tunnel.yourdomain.com --port 4443 --local-port 3000
   ```

## 📁 Project Structure

```
ss-tunnel/
├── ss-server.py              # Server launch script
├── ss-client.py              # Client launch script
├── generate_token.py         # Token generator utility
├── requirements.txt          # Python dependencies
├── setup.py                  # Package installer
├── config/
│   ├── server.yaml           # Server configuration
│   └── client.yaml           # Client configuration
└── tunnel/
    ├── __init__.py
    ├── common.py              # Shared types, constants, helpers
    ├── protocol.py            # Binary wire protocol
    ├── crypto.py              # Encryption & TLS utilities
    ├── server/
    │   ├── main.py            # Server entry point & CLI
    │   ├── relay.py           # Control plane relay
    │   ├── manager.py         # Tunnel & connection manager
    │   ├── http_handler.py    # HTTP tunnel handler
    │   ├── tcp_handler.py     # TCP tunnel handler
    │   ├── auth.py            # Authentication
    │   └── dashboard.py       # Web monitoring dashboard
    └── client/
        ├── main.py            # Client entry point & CLI
        ├── tunnel.py          # Core tunnel connection
        ├── local_proxy.py     # Local service proxy
        └── reconnect.py       # Auto-reconnection logic
```

## ⚠️ Security Notes

- **Change the default auth token** in production
- **Enable TLS** for production deployments
- **Change dashboard credentials** from the defaults
- **Use firewall rules** to restrict access to control ports
- **Generate unique tokens** per client for auditability

## 📜 License

MIT License — use freely for any purpose.
