import uuid
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.year import router as year_mod  # module: app.api.v1.year.router
from app.config import settings
from app.database import get_db
from app.models import CollectionItem, User


def _client(monkeypatch, user_exists=True):
    user = User(id=uuid.uuid4(), username="rich", display_name="Rich")
    item = CollectionItem(
        id=uuid.uuid4(), user_id=user.id, media_type="movie", title="Heat",
        image_url="https://img/heat.jpg", metadata_={"release_date": "1995-12-15"},
        status="watched", notes="private note", tags=["secret"], rating=5,
        is_favorite=True, added_at=datetime(2026, 4, 1, tzinfo=UTC),
        updated_at=datetime(2026, 4, 1, tzinfo=UTC),
        finished_at=datetime(2026, 4, 2, 20, tzinfo=UTC),
    )

    async def find_user(db, username):
        return user if user_exists and username == "rich" else None

    async def load_year_items(db, user_id):
        return [item]

    async def no_db():
        yield None

    monkeypatch.setattr(year_mod, "find_user", find_user)
    monkeypatch.setattr(year_mod, "load_year_items", load_year_items)
    app = FastAPI()
    app.include_router(year_mod.public_router, prefix="/api/v1/public/year")
    app.dependency_overrides[get_db] = no_db
    return TestClient(app)


def test_public_year_disabled_404(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "")
    assert _client(monkeypatch).get("/api/v1/public/year/2026").status_code == 404


def test_public_year_unknown_user_404(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "nobody")
    assert _client(monkeypatch).get("/api/v1/public/year/2026").status_code == 404


def test_public_year_ok_has_cache_header_and_no_notes(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "rich")
    r = _client(monkeypatch).get("/api/v1/public/year/2026")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=300"
    body = r.json()
    assert body["totals"] == {"movie": 1}
    assert body["groups"][0]["items"][0]["release_year"] == 1995
    assert "generated_at" in body
    assert "private note" not in r.text and "secret" not in r.text
    assert str(body).find("user_id") == -1


def test_public_year_out_of_range_year_404(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_YEAR_USER", "rich")
    assert _client(monkeypatch).get("/api/v1/public/year/99999").status_code == 404


def test_review_item_removable_only_when_dated():
    from app.api.v1.year.router import _review_item

    still_going = CollectionItem(
        id=uuid.uuid4(), media_type="show", title="Andor", status="watching",
        image_url=None, finished_at=None,
    )
    dated = CollectionItem(
        id=uuid.uuid4(), media_type="movie", title="Heat", status="watched",
        image_url=None, finished_at=datetime(2026, 4, 2, 20, tzinfo=UTC),
    )
    # Clearing finished_at can't take an undated still-going item out of the year
    assert _review_item(still_going)["removable"] is False
    assert _review_item(dated)["removable"] is True
