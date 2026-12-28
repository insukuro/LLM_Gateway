"""Network policy checks. The live test requires a running compose container."""

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from app import network_check


def test_compose_uses_internal_network_and_published_https():
    compose = yaml.safe_load((Path(__file__).parents[1] / "compose.tls.yml").read_text())
    assert compose["networks"]["isolated"]["internal"] is True
    assert compose["services"]["dlp2"]["networks"] == ["isolated"]
    assert "ports" not in compose["services"]["dlp2"]
    assert set(compose["services"]["proxy"]["networks"]) == {"isolated", "frontend"}
    assert compose["services"]["proxy"]["ports"]
    assert compose["services"]["dlp2"]["read_only"] is True


def test_egress_probe_reports_available_and_blocked(monkeypatch):
    def blocked(*args, **kwargs):
        raise OSError("blocked")

    monkeypatch.setattr(network_check.socket, "create_connection", blocked)
    assert not network_check.external_access_available()

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(network_check.socket, "create_connection", lambda *a, **k: Connection())
    assert network_check.external_access_available()


@pytest.mark.skipif(
    not os.getenv("DLP_TEST_DOCKER_CONTAINER"),
    reason="Set DLP_TEST_DOCKER_CONTAINER to verify a running isolated container",
)
def test_live_container_has_no_external_egress():
    container = os.environ["DLP_TEST_DOCKER_CONTAINER"]

    def docker(*args):
        return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()

    networks = json.loads(
        docker("inspect", "--format", "{{json .NetworkSettings.Networks}}", container)
    )
    assert len(networks) == 1
    for network in networks:
        assert docker("network", "inspect", "--format", "{{.Internal}}", network) == "true"
    docker("exec", container, "python", "-m", "app.network_check")
    docker("exec", container, "python", "-m", "app.healthcheck")
