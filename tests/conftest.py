# tests/conftest.py
import httpx
import pytest
from tests.harness import services


@pytest.fixture(scope="session")
def service_stack():
    with services() as svc:
        yield svc


@pytest.fixture(scope="session")
async def http_client(service_stack):
    async with httpx.AsyncClient(
        base_url=service_stack.base_url,
        headers={"Authorization": f"Bearer {service_stack.token}"},
        timeout=5.0,
    ) as client:
        yield client