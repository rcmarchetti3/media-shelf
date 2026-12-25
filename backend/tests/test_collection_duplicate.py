import uuid
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.collection.router import router
from app.database import get_db
from app.dependencies import get_current_user
from app.models import CollectionItem, User


def test_duplicate_add_says_which_item_is_already_there():
    # Search needs this to point at Up Next, which the Collection page leaves out
    user = User(id=uuid.uuid4(), username="rich")
    existing = CollectionItem(
        id=uuid.uuid4(), user_id=user.id, media_type="show", external_id="287238",
        title="Furious", status="want_to_watch",
    )

    class FakeDB:
        async def execute(self, query):
            return SimpleNamespace(scalar_one_or_none=lambda: existing)

    async def fake_db():
        yield FakeDB()

    app = FastAPI()
    app.include_router(router, prefix="/collection")
    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_current_user] = lambda: user

    r = TestClient(app).post("/collection/", json={
        "media_type": "show", "external_id": "287238", "title": "Furious",
    })
    assert r.status_code == 409
    assert r.json() == {
        "detail": "Item already in your collection",
        "item_id": str(existing.id),
        "status": "want_to_watch",
    }
