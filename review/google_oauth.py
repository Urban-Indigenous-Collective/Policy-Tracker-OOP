"""Google sign-in: OAuth 2.0 authorization-code flow with PKCE, state and nonce.

Scopes are ``openid email profile`` only. The ID token is verified against Google's
published keys; the ``hd`` claim (not the text of the email) decides UIC Workspace admins.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
import urllib.parse
from typing import Any

import jwt
import requests

from review import config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
FLOW_TTL_SECONDS = 600

_jwks_client: jwt.PyJWKClient | None = None


class GoogleError(Exception):
    pass


def configured() -> bool:
    return bool(config.google_client_id() and config.google_client_secret())


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def safe_next(raw: str | None) -> str:
    """Only same-site paths under /review, so the callback can't redirect elsewhere."""
    value = (raw or "").strip()
    if not value.startswith("/review") or value.startswith("//") or "\\" in value:
        return "/review"
    return value[:300]


def begin(next_path: str | None) -> tuple[str, str]:
    """(Google URL to send the browser to, signed flow cookie value)."""
    if not configured():
        raise GoogleError("Google sign-in isn't set up")
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    params = {
        "client_id": config.google_client_id(),
        "redirect_uri": config.google_redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
        "access_type": "online",
    }
    now = int(time.time())
    flow = jwt.encode(
        {"st": state, "nn": nonce, "cv": verifier, "nx": safe_next(next_path), "iat": now, "exp": now + FLOW_TTL_SECONDS, "aud": "mmip-review-oauth"},
        config.jwt_secret(),
        algorithm="HS256",
    )
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}", flow


def read_flow(flow_cookie: str) -> dict[str, Any]:
    try:
        return jwt.decode(flow_cookie, config.jwt_secret(), algorithms=["HS256"], audience="mmip-review-oauth")
    except jwt.PyJWTError as exc:
        raise GoogleError("Sign-in took too long or was started in another window") from exc


def _jwks() -> jwt.PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600)
    return _jwks_client


def exchange_code(code: str, verifier: str) -> str:
    """Trade the code for tokens; return the raw ID token."""
    try:
        resp = requests.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": config.google_client_id(),
                "client_secret": config.google_client_secret(),
                "redirect_uri": config.google_redirect_uri(),
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise GoogleError("Couldn't reach Google") from exc
    if resp.status_code != 200:
        raise GoogleError(f"Google token exchange failed ({resp.status_code})")
    id_token = (resp.json() or {}).get("id_token")
    if not id_token:
        raise GoogleError("Google didn't return an ID token")
    return id_token


def verify_id_token(id_token: str, nonce: str) -> dict[str, Any]:
    try:
        key = _jwks().get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            key.key,
            algorithms=["RS256"],
            audience=config.google_client_id(),
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=60,
        )
    except jwt.PyJWTError as exc:
        raise GoogleError("Google's sign-in token didn't check out") from exc
    if claims.get("iss") not in ISSUERS:
        raise GoogleError("Unexpected token issuer")
    if not nonce or claims.get("nonce") != nonce:
        raise GoogleError("Sign-in token doesn't match this sign-in")
    return claims
