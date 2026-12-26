import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.auth.service import hash_password, verify_password
from app.api.v1.users.router import router
from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User

URL = "/users/me/password"


class FakeDb:
    commits = 0

    async def commit(self):
        self.commits += 1


@pytest.fixture
def setup():
    user = User(id=uuid.uuid4(), username="tess", display_name="Tess", hashed_password=hash_password("old-pass"))
    db = FakeDb()
    app = FastAPI()
    app.include_router(router, prefix="/users")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), user, db


def test_changes_the_password(setup):
    client, user, db = setup
    r = client.post(URL, json={"current_password": "old-pass", "new_password": "new-pass"})
    assert r.status_code == 204
    assert verify_password("new-pass", user.hashed_password)
    assert not verify_password("old-pass", user.hashed_password)
    assert db.commits == 1


def test_wrong_current_password_changes_nothing(setup):
    client, user, db = setup
    r = client.post(URL, json={"current_password": "nope", "new_password": "new-pass"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Current password is wrong"
    assert verify_password("old-pass", user.hashed_password)
    assert db.commits == 0


@pytest.mark.parametrize("new", ["short", "é" * 40])
def test_rejects_too_short_or_too_long(setup, new):
    client, user, _ = setup
    r = client.post(URL, json={"current_password": "old-pass", "new_password": new})
    assert r.status_code == 422
    assert verify_password("old-pass", user.hashed_password)
