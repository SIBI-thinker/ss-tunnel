"""
SS-Tunnel Crypto Utilities
Handles encryption, token generation, and TLS context management.
"""

import os
import ssl
import hashlib
import secrets
import logging
from typing import Optional
from pathlib import Path

logger = logging.getLogger("ss-tunnel")


def generate_token() -> str:
    """Generate a secure random authentication token."""
    return secrets.token_hex(32)


def hash_token(token: str) -> str:
    """Create SHA-256 hash of a token for storage/comparison."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_compare(a: str, b: str) -> bool:
    """Constant-time string comparison to prevent timing attacks."""
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def create_server_ssl_context(
    cert_file: str,
    key_file: str,
    ca_file: Optional[str] = None,
) -> ssl.SSLContext:
    """Create an SSL context for the server."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert_file, key_file)

    if ca_file:
        ctx.load_verify_locations(ca_file)
        ctx.verify_mode = ssl.CERT_OPTIONAL

    # Security hardening
    ctx.set_ciphers(
        "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:DHE+CHACHA20:!aNULL:!MD5:!DSS"
    )
    ctx.options |= ssl.OP_NO_SSLv2 | ssl.OP_NO_SSLv3
    logger.info("TLS context created for server")
    return ctx


def create_client_ssl_context(
    verify: bool = True,
    ca_file: Optional[str] = None,
) -> ssl.SSLContext:
    """Create an SSL context for the client."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2

    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        logger.warning("TLS verification disabled — NOT recommended for production")
    else:
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        if ca_file:
            ctx.load_verify_locations(ca_file)
        else:
            ctx.load_default_certs()

    return ctx


def generate_self_signed_cert(
    cert_path: str = "server.crt",
    key_path: str = "server.key",
    hostname: str = "localhost",
    days: int = 365,
) -> tuple[str, str]:
    """
    Generate a self-signed certificate for development/testing.
    Requires the 'cryptography' package.
    """
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        import datetime

        # Generate key
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        # Generate certificate
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, hostname),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "SS-Tunnel"),
        ])

        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.datetime.utcnow())
            .not_valid_after(datetime.datetime.utcnow() + datetime.timedelta(days=days))
            .add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName(hostname),
                    x509.DNSName("*.tunnel.local"),
                    x509.IPAddress(__import__("ipaddress").IPv4Address("127.0.0.1")),
                ]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )

        # Write files
        with open(key_path, "wb") as f:
            f.write(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            ))

        with open(cert_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))

        logger.info(f"Generated self-signed certificate: {cert_path}, {key_path}")
        return cert_path, key_path

    except ImportError:
        logger.error("cryptography package required for certificate generation")
        raise
