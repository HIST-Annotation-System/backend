from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


def test_health_answers_on_both_paths_with_the_version() -> None:
    client = TestClient(app)
    for path in ("/health", f"{settings.API_V1_STR}/health"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json()["version"] == settings.GIT_SHA
