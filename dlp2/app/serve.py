"""HTTPS-only production entry point. Certificates are provisioned externally."""

import ssl
from pathlib import Path

import uvicorn

from app.core.config import Settings, settings


def tls_context(config: Settings) -> ssl.SSLContext:
    if not config.DLP_TLS_CERT_FILE or not config.DLP_TLS_KEY_FILE:
        raise ValueError("TLS certificate and key are required")
    if not Path(config.DLP_TLS_CERT_FILE).is_file() or not Path(config.DLP_TLS_KEY_FILE).is_file():
        raise ValueError("TLS certificate or key is unavailable")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    password = config.DLP_TLS_KEY_PASSWORD
    try:
        context.load_cert_chain(
            config.DLP_TLS_CERT_FILE,
            config.DLP_TLS_KEY_FILE,
            password.get_secret_value() if password else None,
        )
    except (OSError, ssl.SSLError, ValueError):
        raise ValueError("TLS certificate or key is invalid") from None
    return context


def server_config(settings: Settings) -> uvicorn.Config:
    context = tls_context(settings)
    password = settings.DLP_TLS_KEY_PASSWORD
    config = uvicorn.Config(
        "app.main:app",
        host="0.0.0.0",
        port=settings.DLP_HTTPS_PORT,
        ssl_certfile=settings.DLP_TLS_CERT_FILE,
        ssl_keyfile=settings.DLP_TLS_KEY_FILE,
        ssl_keyfile_password=password.get_secret_value() if password else None,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        ws="none",
    )
    config.load()
    config.ssl = context
    return config


def main() -> None:
    try:
        config = server_config(settings)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
