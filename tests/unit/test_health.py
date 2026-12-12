from fastapi.testclient import TestClient

from app.core.constants import API_PREFIX


def test_health_answers_on_both_paths_with_the_version(client: TestClient) -> None:
    for path in ("/health", f"{API_PREFIX}/health"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json()["version"] == "unknown"
