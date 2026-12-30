"""Verify readiness through the local TLS listener and its configured identity."""

import http.client
import socket
import ssl

from app.core.config import Settings, settings


def check(config: Settings) -> bool:
    if not config.DLP_TLS_SERVER_NAME:
        return False
    try:
        context = ssl.create_default_context(cafile=config.DLP_TLS_CA_FILE)
        with socket.create_connection(("127.0.0.1", config.DLP_HTTPS_PORT), timeout=8) as sock:
            with context.wrap_socket(sock, server_hostname=config.DLP_TLS_SERVER_NAME) as tls:
                tls.sendall(
                    b"GET /health/ready HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
                )
                response = http.client.HTTPResponse(tls)
                response.begin()
                return response.status == 200
    except (OSError, ssl.SSLError, http.client.HTTPException, ValueError):
        return False


if __name__ == "__main__":
    raise SystemExit(0 if check(settings) else 1)
