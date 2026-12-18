import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.exceptions.errors import NotFoundError, register_exception_handlers
from app.middleware.request_logging import REQUEST_ID_HEADER, RequestLoggingMiddleware


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestLoggingMiddleware)
    register_exception_handlers(app)

    @app.get("/ok")
    def ok() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/missing")
    def missing() -> None:
        raise NotFoundError("Nothing here.")

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("boom")

    return TestClient(app, raise_server_exceptions=False)


def test_the_request_id_is_echoed_or_made_up(client: TestClient) -> None:
    assert client.get("/ok", headers={REQUEST_ID_HEADER: "abc"}).headers[REQUEST_ID_HEADER] == "abc"
    assert len(client.get("/ok").headers[REQUEST_ID_HEADER]) == 32
    assert client.get("/missing").headers[REQUEST_ID_HEADER]


def test_an_unexpected_error_is_logged_and_answered_with_the_usual_body(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    response = client.get("/crash")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert any(record.message == "request failed" and record.exc_info for record in caplog.records)
