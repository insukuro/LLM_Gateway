"""Bearer authentication for one or more independently provisioned clients."""

from __future__ import annotations

import hmac
import json
import re
from dataclasses import dataclass, field

from app.core.config import Settings
from app.errors import ApiError

BEARER_TOKEN = re.compile(rb"[A-Za-z0-9._~+/=-]+")


def unique_clients(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for client_id, token in pairs:
        if client_id in result:
            raise ValueError("Duplicate client identifier")
        result[client_id] = token
    return result


@dataclass(frozen=True)
class ClientAuthenticator:
    _clients: tuple[tuple[str, bytes], ...] = field(repr=False)

    @classmethod
    def from_settings(cls, settings: Settings) -> ClientAuthenticator:
        raw = settings.DLP_CLIENT_TOKENS
        if raw is not None and not raw.get_secret_value().strip():
            raw = None
        legacy = settings.DLP_SERVICE_TOKEN or None
        if raw is not None and legacy is not None:
            return cls(())
        clients: object
        if raw is not None:
            try:
                clients = json.loads(raw.get_secret_value(), object_pairs_hook=unique_clients)
            except (ValueError, TypeError):
                return cls(())
        elif legacy is not None:
            clients = {settings.DLP_CLIENT_ID: legacy}
        else:
            return cls(())
        if not isinstance(clients, dict) or not clients:
            return cls(())
        pairs: list[tuple[str, bytes]] = []
        seen: set[bytes] = set()
        for client_id, token in clients.items():
            if not isinstance(client_id, str) or not client_id or client_id.strip() != client_id:
                return cls(())
            if not isinstance(token, str):
                return cls(())
            encoded = token.encode()
            if not BEARER_TOKEN.fullmatch(encoded) or encoded in seen:
                return cls(())
            seen.add(encoded)
            pairs.append((client_id, encoded))
        return cls(tuple(pairs))

    @property
    def ready(self) -> bool:
        return bool(self._clients)

    def authenticate(self, authorization: bytes) -> str:
        parts = authorization.split(b" ")
        if len(parts) != 2 or parts[0].lower() != b"bearer" or not BEARER_TOKEN.fullmatch(parts[1]):
            raise ApiError(401)
        if not self.ready:
            raise ApiError(503)
        matched: str | None = None
        for client_id, token in self._clients:
            if hmac.compare_digest(parts[1], token):
                matched = client_id
        if matched is None:
            raise ApiError(401)
        return matched


def hmac_key(settings: Settings) -> bytes | None:
    secret = settings.DLP_HMAC_KEY
    if secret is None:
        return None
    key = secret.get_secret_value().encode()
    return key if secret.get_secret_value().strip() and len(key) >= 32 else None
