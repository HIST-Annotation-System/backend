"""Who may call the admin-only endpoints of the category, cell type and priority weight routers, end to end over the
unit tests' SQLite database."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import bcrypt
import pytest
from conftest import Factory
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.dependencies.resources import get_resources
from app.exceptions.errors import register_exception_handlers
from app.models import Role
from app.routers import auth, categories, cell_types, priority_weights
from app.services.login_throttle import LoginThrottle

PASSWORD = "correct horse battery"
NOT_ENOUGH_PRIVILEGES = {"detail": "Not enough privileges"}


@pytest.fixture
def client(session_factory: sessionmaker[Session], settings: Settings) -> Iterator[TestClient]:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(auth.router, prefix="/api/v1/auth")
    app.include_router(categories.router, prefix="/api/v1/categories")
    app.include_router(cell_types.router, prefix="/api/v1/cell-types")
    app.include_router(priority_weights.router, prefix="/api/v1/priority-weights")
    resources = SimpleNamespace(settings=settings, session_factory=session_factory, login_throttle=LoginThrottle())
    app.dependency_overrides[get_resources] = lambda: resources
    with TestClient(app) as client:
        yield client


def sign_in(client: TestClient, session_factory: sessionmaker[Session], role: Role, first_login: bool = False) -> None:
    with session_factory() as session:
        factory = Factory(session)
        account = factory.account(
            role,
            None if role == Role.ADMIN else factory.organization(),
            hashed_password=bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt()).decode(),
            is_first_login=first_login,
        )
        session.commit()
        username = account.username
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200


def seed_category(session_factory: sessionmaker[Session]) -> int:
    from app.models import Category

    with session_factory() as session:
        category = Category(name="Seeded")
        session.add(category)
        session.commit()
        return category.id


def seed_cell_type(session_factory: sessionmaker[Session]) -> int:
    from app.models import CellType

    with session_factory() as session:
        cell_type = CellType(name="Seeded")
        session.add(cell_type)
        session.commit()
        return cell_type.id


ADMIN_ONLY: list[tuple[str, str, dict[str, Any] | None, int]] = [
    ("post", "/api/v1/categories/", {"name": "New"}, 200),
    ("delete", "/api/v1/categories/{category_id}", None, 200),
    ("post", "/api/v1/cell-types/", {"name": "New"}, 201),
    ("put", "/api/v1/cell-types/{cell_type_id}", {"name": "Renamed"}, 200),
    ("delete", "/api/v1/cell-types/{cell_type_id}", None, 204),
    ("patch", "/api/v1/priority-weights/", {"weights": {"entropy": 1}}, 200),
]


def call(
    client: TestClient, session_factory: sessionmaker[Session], method: str, path: str, body: dict[str, Any] | None
) -> Any:
    url = path.format(category_id=seed_category(session_factory), cell_type_id=seed_cell_type(session_factory))
    return client.request(method, url, json=body)


class TestAdminOnly:
    @pytest.mark.parametrize(("method", "path", "body", "status"), ADMIN_ONLY)
    def test_system_admin_may(
        self,
        client: TestClient,
        session_factory: sessionmaker[Session],
        method: str,
        path: str,
        body: dict[str, Any] | None,
        status: int,
    ) -> None:
        sign_in(client, session_factory, Role.ADMIN)
        assert call(client, session_factory, method, path, body).status_code == status

    @pytest.mark.parametrize("role", [Role.ANNOTATOR, Role.ORG_ADMIN])
    @pytest.mark.parametrize(("method", "path", "body", "status"), ADMIN_ONLY)
    def test_everyone_else_is_refused(
        self,
        client: TestClient,
        session_factory: sessionmaker[Session],
        role: Role,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        status: int,
    ) -> None:
        sign_in(client, session_factory, role)
        response = call(client, session_factory, method, path, body)
        assert (response.status_code, response.json()) == (403, NOT_ENOUGH_PRIVILEGES)

    @pytest.mark.parametrize(("method", "path", "body", "status"), ADMIN_ONLY)
    def test_signed_out(
        self,
        client: TestClient,
        session_factory: sessionmaker[Session],
        method: str,
        path: str,
        body: dict[str, Any] | None,
        status: int,
    ) -> None:
        response = call(client, session_factory, method, path, body)
        assert (response.status_code, response.json()) == (401, {"detail": "Not authenticated"})
        assert response.headers["WWW-Authenticate"] == "Bearer"

    @pytest.mark.parametrize(("method", "path", "body", "status"), ADMIN_ONLY)
    def test_admin_still_on_the_temporary_password(
        self,
        client: TestClient,
        session_factory: sessionmaker[Session],
        method: str,
        path: str,
        body: dict[str, Any] | None,
        status: int,
    ) -> None:
        sign_in(client, session_factory, Role.ADMIN, first_login=True)
        response = call(client, session_factory, method, path, body)
        assert (response.status_code, response.json()) == (403, {"detail": "Profile setup required"})

    def test_refusal_comes_before_body_validation(
        self, client: TestClient, session_factory: sessionmaker[Session]
    ) -> None:
        sign_in(client, session_factory, Role.ANNOTATOR)
        response = client.post("/api/v1/cell-types/", json={"name": ""})
        assert (response.status_code, response.json()) == (403, NOT_ENOUGH_PRIVILEGES)

    def test_admin_body_is_still_validated(self, client: TestClient, session_factory: sessionmaker[Session]) -> None:
        sign_in(client, session_factory, Role.ADMIN)
        assert client.post("/api/v1/cell-types/", json={"name": ""}).status_code == 422


class TestReadsForEveryone:
    @pytest.mark.parametrize("role", [Role.ANNOTATOR, Role.ORG_ADMIN, Role.ADMIN])
    @pytest.mark.parametrize(
        "path", ["/api/v1/categories/", "/api/v1/cell-types/", "/api/v1/priority-weights/", "/api/v1/cell-types/{id}"]
    )
    def test_any_signed_in_user_reads(
        self, client: TestClient, session_factory: sessionmaker[Session], role: Role, path: str
    ) -> None:
        sign_in(client, session_factory, role)
        assert client.get(path.format(id=seed_cell_type(session_factory))).status_code == 200
