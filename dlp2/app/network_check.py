"""Probe external TCP egress from inside the service container."""

import socket

PROBES = (("1.1.1.1", 443), ("8.8.8.8", 443))


def external_access_available() -> bool:
    for address in PROBES:
        try:
            with socket.create_connection(address, timeout=3):
                return True
        except OSError:
            continue
    return False


if __name__ == "__main__":
    raise SystemExit(1 if external_access_available() else 0)
