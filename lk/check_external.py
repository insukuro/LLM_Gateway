"""Проверка итоговой конфигурации общего стенда без запуска контейнеров."""

import json
import subprocess
from ipaddress import IPv4Address
from pathlib import Path
from urllib.parse import urlsplit


def check_url(name: str, value: str, scheme: str, port: int) -> None:
    # URL Redis может содержать пароль. В ошибке указываем только имя настройки.
    try:
        url = urlsplit(value)
        if not url.hostname or url.scheme != scheme or url.query or url.fragment:
            raise ValueError
        if scheme == "https" and url.username is not None:
            raise ValueError
        default_port = 443 if scheme == "https" else 6379
        if (url.port if url.port is not None else default_port) != port:
            raise ValueError
        if name == "PUBLIC_ORIGIN" and value != f"https://{url.netloc}":
            raise ValueError
    except ValueError:
        raise SystemExit(f"Проверьте {name}. Требуется {scheme}, порт {port}.") from None


def main() -> None:
    command = [
        "docker",
        "compose",
        "-f",
        "compose.yaml",
        "-f",
        "compose.external.yaml",
        "config",
        "--format",
        "json",
    ]
    # Полная конфигурация содержит секреты и не должна попадать в отчёт.
    result = subprocess.run(command, cwd=Path(__file__).parent, capture_output=True)
    if result.returncode:
        raise SystemExit("Не удалось собрать Compose. Проверьте переменные общего стенда.")
    config = json.loads(result.stdout)
    services = config["services"]
    api = services["api"]["environment"]
    events = services["events"]["environment"]
    check_url("PUBLIC_ORIGIN", api["PUBLIC_ORIGIN"], "https", 443)
    check_url("ROUTER_BASE_URL", api["ROUTER_BASE_URL"], "https", 443)
    check_url("EVENTS_REDIS_URL", events["EVENTS_REDIS_URL"], "rediss", 6380)
    if services["worker"]["environment"]["ROUTER_BASE_URL"] != api["ROUTER_BASE_URL"]:
        raise SystemExit("Адрес Router у API и обработчика отличается.")
    if {"events-redis", "events-init", "router-stub"} & services.keys():
        raise SystemExit("На общем стенде включены локальные сервисы.")
    networks = config["networks"]
    if not networks["default"].get("internal"):
        raise SystemExit("Внутренняя сеть ЛК должна быть изолирована.")
    for network, allowed in (("router", {"api", "worker"}), ("stream", {"events"})):
        connected = {
            name
            for name, service in services.items()
            if network in service.get("networks", {})
        }
        if not networks[network].get("external") or connected != allowed:
            raise SystemExit(f"Проверьте подключения к сети {network}.")
    if networks["router"]["name"] == networks["stream"]["name"]:
        raise SystemExit("Для Router и общего Redis нужны раздельные сети.")
    if api["LOCAL_DOCS"] != "false" or services["ocr"]["network_mode"] != "none":
        raise SystemExit("Проверьте отключение документации API и изоляцию OCR.")
    published = [name for name, service in services.items() if service.get("ports")]
    ports = services["api"].get("ports", [])
    if published != ["api"] or len(ports) != 1 or ports[0]["published"] != "443":
        raise SystemExit("Публиковать можно только HTTPS API на порту 443.")
    try:
        address = IPv4Address(ports[0].get("host_ip", ""))
        if address.is_unspecified or address.is_loopback or address.is_multicast:
            raise ValueError
    except ValueError:
        raise SystemExit("LK_BIND_IP должен задавать IPv4 интерфейса стенда.") from None
    if api["DEMO"] not in {"true", "false"}:
        raise SystemExit("DEMO должен быть true или false.")
    print(f"Конфигурация общего стенда проверена. HTTPS 443, DEMO={api['DEMO']}")


if __name__ == "__main__":
    main()
