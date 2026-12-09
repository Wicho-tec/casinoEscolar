"""Utilidades de seguridad: contraseñas bcrypt, tokens firmados HMAC y firma de Webhook MP."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

import bcrypt


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=10)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_session_token(
    user_id: int, secret_key: str, ttl_seconds: int = 86400 * 7, session_version: int = 0
) -> str:
    payload = {
        "uid": int(user_id),
        "sv": int(session_version),
        "exp": int(time.time()) + ttl_seconds,
        "jti": secrets.token_hex(8),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(secret_key.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: Optional[str], secret_key: str) -> Optional[tuple[int, int]]:
    """Devuelve (user_id, session_version) si la firma y la expiración son válidas."""
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(
            secret_key.encode("utf-8"), b64.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return None
        padding = "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(b64 + padding).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return int(payload["uid"]), int(payload.get("sv", 0))
    except Exception:
        return None


def build_mp_webhook_manifest(data_id: str, x_request_id: str, ts: str) -> str:
    """Construye el manifiesto exacto requerido por Mercado Pago:
    id:{data.id};request-id:{x-request-id};ts:{ts};
    """
    normalized_id = str(data_id).strip().lower()
    return f"id:{normalized_id};request-id:{x_request_id.strip()};ts:{ts.strip()};"


def build_mp_webhook_signature(
    data_id: str, x_request_id: str, ts: str, webhook_secret: str
) -> str:
    manifest = build_mp_webhook_manifest(data_id=data_id, x_request_id=x_request_id, ts=ts)
    digest = hmac.new(
        webhook_secret.encode("utf-8"),
        manifest.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"ts={ts.strip()},v1={digest}"


def verify_mp_webhook_signature(
    x_signature: Optional[str],
    x_request_id: Optional[str],
    data_id: Optional[str],
    webhook_secret: str,
) -> bool:
    """Valida el encabezado x-signature de Mercado Pago con HMAC-SHA256."""
    if not webhook_secret:
        return True
    if not x_signature or not x_request_id or data_id is None or str(data_id).strip() == "":
        return False

    parts: dict[str, str] = {}
    for item in x_signature.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip().lower()] = v.strip()

    ts = parts.get("ts")
    v1 = parts.get("v1")
    if not ts or not v1:
        return False

    manifest = build_mp_webhook_manifest(data_id=str(data_id), x_request_id=x_request_id, ts=ts)
    expected_v1 = hmac.new(
        webhook_secret.encode("utf-8"),
        manifest.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected_v1.lower(), v1.lower())
