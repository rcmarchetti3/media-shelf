import uuid
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.now import router as now_mod
from app.config import settings
from app.database import get_db
from app.models import CollectionItem, User


def _client(monkeypatch, user_exists=True):
    user = User(id=uuid.uuid4(), username="rich", display_name="Rich")
    item = CollectionItem(
        id=uuid.uuid4(), user_id=user.id, media_type="show", title="Andor",
        image_url="https://img/andor.jpg", metadata_={"first_air_date": "2022-09-21"},
        status="watching", notes="private note", tags=["secret"], rating=4,
        is_favorite=True, added_at=datetime(2026, 4, 1, tzinfo=UTC),
        updated_at=datetime(2026, 12, 1, tzinfo=UTC),
    )

    async def find_user(db, username):
        return user if user_exists and username == "rich" else None

    async def load_watching(db, user_id):
        return [item]

    async def no_db():
        yield None

    monkeypatch.setattr(now_mod, "find_user", find_user)
    monkeypatch.setattr(now_mod, "load_watching", load_watching)
    app = FastAPI()
    app.include_router(now_mod.public_router, prefix="/api/v1/public/now")
    app.dependency_overrides[get_db] = no_db
    return TestClient(app)


def test_watching_disabled_404(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "")
    assert _client(monkeypatch).get("/api/v1/public/now/watching").status_code == 404


def test_watching_unknown_user_404(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "nobody")
    assert _client(monkeypatch).get("/api/v1/public/now/watching").status_code == 404


def test_watching_ok_shape_and_no_private_fields(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "rich")
    r = _client(monkeypatch).get("/api/v1/public/now/watching")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=300"
    body = r.json()
    first = body["items"][0]
    assert first["title"] == "Andor"
    assert first["media_type"] == "show"
    assert first["release_year"] == 2022
    assert "generated_at" in body
    assert "private note" not in r.text and "secret" not in r.text
    assert "rating" not in first and "user_id" not in first
