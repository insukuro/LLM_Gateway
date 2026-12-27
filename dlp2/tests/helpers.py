import time

from fastapi.testclient import TestClient


def wait_done(client: TestClient, request_id: str, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"/interop/v1/check/{request_id}", headers=headers)
        assert response.status_code == 200
        result = response.json()
        if result["status"] != "pending":
            return result
        time.sleep(0.01)
    raise AssertionError("Task did not finish")
