import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.recommendations import router as rec_mod
from app.database import get_db
from app.dependencies import get_current_user
from app.models.collection_item import CollectionItem
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.user import User


def _found(external_id, title):
    return {"media_type": "movie", "external_id": external_id, "title": title, "because": "Heat"}


def test_candidates_leave_out_owned_repeated_and_waved_off(monkeypatch):
    user = User(id=uuid.uuid4(), username="rich", display_name="Rich")
    items = [
        CollectionItem(id=uuid.uuid4(), media_type="movie", external_id="1", title="Heat", metadata_={}),
        CollectionItem(id=uuid.uuid4(), media_type="movie", external_id=None, title="The Insider", metadata_={}),
    ]
    feedback = [
        RecommendationFeedback(media_type="movie", external_id="3", title="Cats", kind="not_interested"),
    ]

    async def load(db, user_id):
        return items, feedback

    async def catalog(*args):
        return [
            _found("1", "Heat"), _found("2", "The Insider"), _found("3", "Cats"),
            _found("4", "Thief"), _found("4", "Thief"),
        ]

    async def no_db():
        yield None

    monkeypatch.setattr(rec_mod, "load_library", load)
    monkeypatch.setattr(rec_mod, "catalog_candidates", catalog)
    app = FastAPI()
    app.include_router(rec_mod.router, prefix="/recommendations")
    app.dependency_overrides[get_db] = no_db
    app.dependency_overrides[get_current_user] = lambda: user

    body = TestClient(app).get("/recommendations/candidates").json()
    assert [c["title"] for c in body["candidates"]] == ["Thief"]
    assert body["candidates"][0]["because"] == "Heat"
    assert body["passed"] == [
        {"media_type": "movie", "external_id": "3", "title": "Cats", "kind": "not_interested"}
    ]
