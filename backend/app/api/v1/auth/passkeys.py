"""Signing in with a passkey (WebAuthn). Off until PASSKEY_ORIGIN is set."""

import json
import secrets
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.passkey import Passkey
from app.models.user import User
from app.schemas.auth import PasskeyCreate, PasskeyLogin, PasskeyOptionsRequest, PasskeyResponse, TokenResponse

from .service import make_tokens, verify_password

router = APIRouter()

CHALLENGE_SECONDS = 300
MOST_CHALLENGES = 1000


class Challenges:
    """Challenges waiting for an answer. Each works once, for the person it was
    made for (None when signing in). In memory, which is enough for the one
    server process this app runs."""

    def __init__(self) -> None:
        self._waiting: dict[str, tuple[bytes, uuid.UUID | None, float]] = {}

    def new(self, user_id: uuid.UUID | None) -> tuple[str, bytes]:
        now = time.monotonic()
        self._waiting = {k: v for k, v in self._waiting.items() if v[2] > now}
        while len(self._waiting) >= MOST_CHALLENGES:
            self._waiting.pop(next(iter(self._waiting)))
        key, challenge = secrets.token_urlsafe(16), secrets.token_bytes(32)
        self._waiting[key] = (challenge, user_id, now + CHALLENGE_SECONDS)
        return key, challenge

    def take(self, key: str, user_id: uuid.UUID | None) -> bytes:
        challenge, owner, expires = self._waiting.pop(key, (b"", None, 0.0))
        if not challenge or owner != user_id or expires < time.monotonic():
            raise HTTPException(status_code=400, detail="That took too long. Try again.")
        return challenge


challenges = Challenges()


def site() -> tuple[str, str]:
    """The origin passkeys belong to, and its host name."""
    origin = settings.PASSKEY_ORIGIN.rstrip("/")
    host = urlsplit(origin).hostname
    if not host:
        raise HTTPException(status_code=404, detail="Passkeys are off")
    return origin, host


@router.get("/available")
async def available() -> bool:
    return bool(settings.PASSKEY_ORIGIN)


@router.get("", response_model=list[PasskeyResponse])
async def list_passkeys(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    rows = await db.execute(select(Passkey).where(Passkey.user_id == user.id).order_by(Passkey.created_at))
    return list(rows.scalars())


@router.post("/options")
async def registration_options(
    data: PasskeyOptionsRequest, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    _, host = site()
    # A passkey outlives the session, so a borrowed session alone can't add one.
    if not verify_password(data.current_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is wrong")
    existing = await db.execute(select(Passkey.credential_id).where(Passkey.user_id == user.id))
    key, challenge = challenges.new(user.id)
    options = generate_registration_options(
        rp_id=host,
        rp_name="MediaShelf",
        user_id=user.id.bytes,
        user_name=user.username,
        user_display_name=user.display_name,
        challenge=challenge,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=c) for c in existing.scalars()],
    )
    return {"challenge_id": key, "options": json.loads(options_to_json(options))}


@router.post("", response_model=PasskeyResponse, status_code=201)
async def add_passkey(
    data: PasskeyCreate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    origin, host = site()
    challenge = challenges.take(data.challenge_id, user.id)
    try:
        verified = verify_registration_response(
            credential=data.credential,
            expected_challenge=challenge,
            expected_rp_id=host,
            expected_origin=origin,
            require_user_verification=True,
        )
    except WebAuthnException as err:
        raise HTTPException(status_code=400, detail="That passkey couldn't be checked") from err
    passkey = Passkey(
        user_id=user.id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        name=data.name,
    )
    db.add(passkey)
    await db.commit()
    await db.refresh(passkey)
    return passkey


@router.delete("/{passkey_id}", status_code=204)
async def remove_passkey(
    passkey_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    passkey = await db.get(Passkey, passkey_id)
    if not passkey or passkey.user_id != user.id:
        raise HTTPException(status_code=404, detail="Passkey not found")
    await db.delete(passkey)
    await db.commit()


@router.post("/login/options")
async def login_options():
    _, host = site()
    key, challenge = challenges.new(None)
    options = generate_authentication_options(
        rp_id=host, challenge=challenge, user_verification=UserVerificationRequirement.REQUIRED
    )
    return {"challenge_id": key, "options": json.loads(options_to_json(options))}


@router.post("/login", response_model=TokenResponse)
async def login_with_passkey(data: PasskeyLogin, db: AsyncSession = Depends(get_db)):
    origin, host = site()
    challenge = challenges.take(data.challenge_id, None)
    # 400, not 401: the web app answers a 401 by refreshing the session
    refused = HTTPException(status_code=400, detail="That passkey isn't set up here")
    try:
        credential_id = base64url_to_bytes(str(data.credential.get("rawId", "")))
    except ValueError as err:
        raise refused from err
    row = await db.execute(select(Passkey).where(Passkey.credential_id == credential_id))
    passkey = row.scalar_one_or_none()
    user = await db.get(User, passkey.user_id) if passkey else None
    if not passkey or not user or not user.is_active:
        raise refused
    try:
        verified = verify_authentication_response(
            credential=data.credential,
            expected_challenge=challenge,
            expected_rp_id=host,
            expected_origin=origin,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException as err:
        raise refused from err
    passkey.sign_count = verified.new_sign_count
    passkey.last_used_at = datetime.now(UTC)
    await db.commit()
    return make_tokens(user.id)
