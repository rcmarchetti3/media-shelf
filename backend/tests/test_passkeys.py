"""Passkeys against a software authenticator, so the real checks run."""

import hashlib
import json
import uuid
from datetime import UTC, datetime

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url as b64

from app.api.v1.auth import passkeys as mod
from app.api.v1.auth.service import decode_token, hash_password
from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User

ORIGIN = "https://shelf.example.com"
HOST = "shelf.example.com"


class Authenticator:
    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = uuid.uuid4().bytes
        self.count = 0

    def _client_data(self, kind, challenge, origin):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()

    def _auth_data(self, flags):
        return hashlib.sha256(HOST.encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")

    def create(self, options, origin=ORIGIN):
        point = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32, "big"), -3: point.y.to_bytes(32, "big")})
        # 0x45: present, verified, and carrying the new key
        data = self._auth_data(0x45) + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        return self._answer({
            "attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})),
            "clientDataJSON": b64(self._client_data("webauthn.create", options["challenge"], origin)),
        })

    def get(self, options, origin=ORIGIN, flags=0x05):
        self.count += 1
        data, client = self._auth_data(flags), self._client_data("webauthn.get", options["challenge"], origin)
        signature = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return self._answer({
            "authenticatorData": b64(data), "clientDataJSON": b64(client), "signature": b64(signature),
        })

    def _answer(self, response):
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "clientExtensionResults": {}, "response": response}


class Result:
    def __init__(self, rows):
        self.rows = rows

    def scalars(self):
        return self.rows

    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None


class FakeDb:
    def __init__(self, user):
        self.user, self.passkeys = user, []

    async def execute(self, query):
        wanted = list(query.compile().params.values())
        rows = [p for p in self.passkeys if p.credential_id in wanted or p.user_id in wanted]
        only_ids = [c["name"] for c in query.column_descriptions] == ["credential_id"]
        return Result([p.credential_id for p in rows] if only_ids else rows)

    async def get(self, model, key):
        return next((r for r in [self.user, *self.passkeys] if isinstance(r, model) and r.id == key), None)

    def add(self, row):
        self.passkeys.append(row)

    async def delete(self, row):
        self.passkeys.remove(row)

    async def refresh(self, row):
        row.id, row.created_at = uuid.uuid4(), datetime.now(UTC)

    async def commit(self):
        pass


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(settings, "PASSKEY_ORIGIN", ORIGIN)
    user = User(id=uuid.uuid4(), username="tess", display_name="Tess", is_active=True,
                hashed_password=hash_password("shelf-pass"))
    db = FakeDb(user)
    app = FastAPI()
    app.include_router(mod.router, prefix="/passkeys")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), db, Authenticator()


def register(client, device, **kwargs):
    start = client.post("/passkeys/options", json={"current_password": "shelf-pass"}).json()
    body = {"challenge_id": start["challenge_id"], "name": "iPhone",
            "credential": device.create(start["options"], **kwargs)}
    return client.post("/passkeys", json=body), body


def sign_in(client, device, **kwargs):
    start = client.post("/passkeys/login/options").json()
    body = {"challenge_id": start["challenge_id"], "credential": device.get(start["options"], **kwargs)}
    return client.post("/passkeys/login", json=body), body


def test_add_then_sign_in(setup):
    client, db, device = setup
    assert register(client, device)[0].status_code == 201
    r, _ = sign_in(client, device)
    assert r.status_code == 200
    assert decode_token(r.json()["access_token"])["sub"] == str(db.user.id)
    assert db.passkeys[0].sign_count == 1 and db.passkeys[0].last_used_at


def test_adding_needs_the_current_password(setup):
    client, _, _ = setup
    r = client.post("/passkeys/options", json={"current_password": "nope"})
    assert (r.status_code, r.json()["detail"]) == (400, "Current password is wrong")


def test_answers_work_once(setup):
    client, _, device = setup
    _, body = register(client, device)
    assert client.post("/passkeys", json=body).status_code == 400
    _, body = sign_in(client, device)
    assert client.post("/passkeys/login", json=body).status_code == 400


def test_refuses_other_sites_and_other_keys(setup):
    client, db, device = setup
    assert register(client, device, origin="https://evil.example.com")[0].status_code == 400
    register(client, device)
    assert sign_in(client, device, origin="https://evil.example.com")[0].status_code == 400
    # No Face ID or passcode check on the device
    assert sign_in(client, device, flags=0x01)[0].status_code == 400
    impostor = Authenticator()
    impostor.id = device.id
    impostor.count = 5
    assert sign_in(client, impostor)[0].status_code == 400
    assert sign_in(client, Authenticator())[0].status_code == 400


def test_deactivated_account_cannot_sign_in(setup):
    client, db, device = setup
    register(client, device)
    db.user.is_active = False
    assert sign_in(client, device)[0].status_code == 400


def test_removed_passkey_stops_working(setup):
    client, _, device = setup
    added = register(client, device)[0].json()
    assert client.delete(f"/passkeys/{added['id']}").status_code == 204
    assert sign_in(client, device)[0].status_code == 400


def test_off_until_configured(setup, monkeypatch):
    client, _, _ = setup
    assert client.get("/passkeys/available").json() is True
    monkeypatch.setattr(settings, "PASSKEY_ORIGIN", "")
    assert client.get("/passkeys/available").json() is False
    assert client.post("/passkeys/login/options").status_code == 404
