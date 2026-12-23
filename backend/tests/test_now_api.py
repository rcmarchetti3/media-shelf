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


def _vinyl_client(monkeypatch):
    user = User(id=uuid.uuid4(), username="rich", display_name="Rich")
    keep = CollectionItem(
        id=uuid.uuid4(), user_id=user.id, media_type="vinyl", title="Kind of Blue",
        image_url="https://img/kob.jpg", status=None, notes="private note", tags=["secret"], rating=5,
        metadata_={"artist": "Miles Davis", "year": 1959, "genres": ["Jazz"], "styles": ["Modal"]},
    )
    gone = CollectionItem(
        id=uuid.uuid4(), user_id=user.id, media_type="vinyl", title="Old One",
        status="letting_go", metadata_={"artist": "Nobody"},
    )

    async def find_user(db, username):
        return user if username == "rich" else None

    async def load_vinyl(db, user_id):
        return [(keep, datetime(2026, 12, 1, tzinfo=UTC)), (gone, None)]

    async def no_db():
        yield None

    monkeypatch.setattr(now_mod, "find_user", find_user)
    monkeypatch.setattr(now_mod, "load_vinyl", load_vinyl)
    app = FastAPI()
    app.include_router(now_mod.public_router, prefix="/api/v1/public/now")
    app.dependency_overrides[get_db] = no_db
    return TestClient(app)


def test_vinyl_disabled_404(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "")
    assert _vinyl_client(monkeypatch).get("/api/v1/public/now/vinyl").status_code == 404


def test_vinyl_shape_skips_letting_go_and_private_fields(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "rich")
    r = _vinyl_client(monkeypatch).get("/api/v1/public/now/vinyl")
    assert r.status_code == 200
    records = r.json()["records"]
    assert [x["title"] for x in records] == ["Kind of Blue"]
    first = records[0]
    assert first["artist"] == "Miles Davis"
    assert first["year"] == 1959
    assert first["genres"] == ["Jazz"]
    assert first["last_played_at"].startswith("2026-12-01")
    for private in ("notes", "tags", "rating"):
        assert private not in first
