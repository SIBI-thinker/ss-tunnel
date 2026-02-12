#!/usr/bin/env python3
"""
SS-Tunnel Token Generator
Generate secure authentication tokens for clients.
"""

import secrets
import sys


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 1

    print("=" * 66)
    print("  SS-Tunnel — Token Generator")
    print("=" * 66)

    for i in range(count):
        token = secrets.token_hex(32)
        print(f"\n  Token {i + 1}: {token}")

    print("\n  Add these tokens to config/server.yaml under auth.tokens")
    print("  Give the token to clients for config/client.yaml auth_token")
    print("=" * 66)


if __name__ == "__main__":
    main()
