from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

PATH = "/.well-known/apple-app-site-association"


def test_off_until_the_team_is_set(monkeypatch):
    monkeypatch.setattr(settings, "APPLE_TEAM_ID", "")
    assert TestClient(app).get(PATH).status_code == 404


def test_names_the_app_for_links_and_passkeys(monkeypatch):
    monkeypatch.setattr(settings, "APPLE_TEAM_ID", "TEAM123456")
    r = TestClient(app).get(PATH)
    assert r.headers["content-type"] == "application/json"
    app_id = "TEAM123456.com.rcmarchetti.mediashelf"
    assert r.json()["applinks"]["details"][0]["appIDs"] == [app_id]
    assert r.json()["webcredentials"]["apps"] == [app_id]
