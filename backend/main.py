"""Servidor principal FastAPI - Royal Stake MX (Proyecto Escolar con Fichas Virtuales).

Reglas inquebrantables de arquitectura y seguridad:
1. SOLO SALE LO QUE ENTRÓ: el único "retiro" es la devolución en Mercado Pago de una compra propia
   acreditada (mismo pago, mismo monto). Las ganancias nunca se convierten en dinero.
2. SALDO 100% EN SERVIDOR: El navegador jamás envía saldos ni resultados de juegos o pagos.
3. MERCADO PAGO CHECKOUT PRO SEGURO:
   - Todo secreto/configurable por variables de entorno (.env fuera de git).
   - Validación directa contra la API de Mercado Pago (status=approved, currency_id=MXN,
     monto exacto del paquete y external_reference = id de compra).
   - Idempotencia estricta (transacción BEGIN IMMEDIATE + mp_payment_id UNIQUE).
   - Webhook con validación HMAC-SHA256 de x-signature y reverso automático en contracargos/devoluciones.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.config import Settings
from backend.database import atomic_transaction, get_connection, init_db, utc_now_iso, utc_today_prefix
from backend.games_engine import (
    SPORTS_CATALOG,
    SPORTS_INDEX,
    create_shuffled_shoe,
    evaluate_blackjack_showdown,
    get_slots_paytable,
    is_natural_blackjack,
    play_dealer_turn,
    serialize_blackjack_hand,
    simulate_sport_event,
    spin_slots_5x3,
    blackjack_hand_value,
)
from backend.mp_client import HttpMercadoPagoClient, MercadoPagoAPIError, MercadoPagoGateway
from backend.security import (
    create_session_token,
    hash_password,
    verify_mp_webhook_signature,
    verify_password,
    verify_session_token,
)

COOKIE_NAME = "royal_stake_session"
LEYENDA_OBLIGATORIA = (
    "Entiendo que las fichas no tienen valor en dinero y los premios no se pagan en dinero. Solo puedo "
    "pedir la devolución de una compra propia por el mismo monto pagado, si aún tengo esas fichas. "
    "Soy mayor de 18 años."
)
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,24}$")
MP_PAYMENT_ID_RE = re.compile(r"^[0-9]{1,20}$")
BONO_COOLDOWN = timedelta(hours=24)
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class _Throttle:
    """Ventana deslizante en memoria para frenar fuerza bruta (SEC-02).
    shortcut: vive en un solo proceso; con varios workers/instancias moverlo a Redis o a la BD.
    """

    def __init__(self, max_hits: int, window_seconds: int):
        self.max_hits = max_hits
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str) -> deque:
        q = self._hits[key]
        limit = time.monotonic() - self.window
        while q and q[0] < limit:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key)) >= self.max_hits

    def hit(self, key: str) -> None:
        with self._lock:
            self._prune(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


# ============================================================================
# Esquemas Pydantic estrictos (extra="forbid" impide inyección de campos como "saldo")
# ============================================================================


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AuthPayload(StrictModel):
    username: str = Field(..., min_length=3, max_length=24)
    password: str = Field(..., min_length=6, max_length=72)

    @field_validator("password")
    @classmethod
    def _bcrypt_limit(cls, v: str) -> str:
        # SEC-06: bcrypt rechaza >72 bytes (antes provocaba error 500 con acentos/emojis).
        if len(v.encode("utf-8")) > 72:
            raise ValueError("La contraseña no puede superar 72 bytes.")
        return v


class BlackjackStartPayload(StrictModel):
    bet: int = Field(..., ge=10, le=100000)


class BlackjackActionPayload(StrictModel):
    hand_id: str = Field(..., min_length=4, max_length=64)
    action: Literal["hit", "stand", "double"]


class SlotsSpinPayload(StrictModel):
    bet: int = Field(..., ge=10, le=100000)


class SportSelectionItem(StrictModel):
    event_id: str = Field(..., min_length=2, max_length=64)
    market_key: str = Field(..., min_length=2, max_length=32)


class SportsBetPayload(StrictModel):
    apuesta: int = Field(..., ge=10, le=100000)
    selecciones: list[SportSelectionItem] = Field(..., min_length=1, max_length=6)


class CrearCompraPayload(StrictModel):
    pesos: int = Field(..., gt=0)
    acepta_terminos: bool


def _client_ip(request: Request, s: Settings) -> str:
    """IP para los limitadores. Tras el proxy de Render todas llegan con la IP del proxy."""
    if s.confiar_cf_connecting_ip:
        cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
        if cf_ip:
            return cf_ip
    return request.client.host if request.client else "?"


# ============================================================================
# Helpers de base de datos y contabilidad de fichas
# ============================================================================


def _record_ledger(
    conn,
    user_id: int,
    tipo: str,
    delta: int,
    saldo_despues: int,
    referencia: Optional[str] = None,
    detalle: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO movimientos_fichas (user_id, tipo, delta, saldo_despues, referencia, detalle, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, tipo, int(delta), int(saldo_despues), referencia, detalle, utc_now_iso()),
    )


def _format_user(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": row["username"],
        "fichas": int(row["fichas"]),
        "created_at": row["created_at"],
    }


def _format_compra(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "pesos": int(row["pesos"]),
        "fichas": int(row["fichas"]),
        "estado": row["estado"],
        "modo": row["modo"],
        "mp_preference_id": row["mp_preference_id"],
        "mp_payment_id": row["mp_payment_id"],
        "checkout_url": row["checkout_url"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "accredited_at": row["accredited_at"],
        "refunded_at": row["refunded_at"],
    }


def _get_daily_used_mxn(conn, user_id: int) -> int:
    """Suma los pesos MXN de compras acreditadas o pendientes del día actual para respetar el tope diario."""
    today_prefix = utc_today_prefix()
    row = conn.execute(
        """
        SELECT COALESCE(SUM(pesos), 0) AS total
        FROM compras
        WHERE user_id = ?
          AND estado IN ('acreditada', 'pendiente')
          AND (created_at LIKE ? OR accredited_at LIKE ?)
        """,
        (user_id, f"{today_prefix}%", f"{today_prefix}%"),
    ).fetchone()
    return int(row["total"]) if row else 0


def _get_daily_accredited_mxn(conn, user_id: int) -> int:
    today_prefix = utc_today_prefix()
    row = conn.execute(
        """
        SELECT COALESCE(SUM(pesos), 0) AS total
        FROM compras
        WHERE user_id = ?
          AND estado = 'acreditada'
          AND (accredited_at LIKE ? OR created_at LIKE ?)
        """,
        (user_id, f"{today_prefix}%", f"{today_prefix}%"),
    ).fetchone()
    return int(row["total"]) if row else 0


def _amounts_match_exact(payment_amount: Any, expected_pesos: int) -> bool:
    try:
        if payment_amount is None:
            return False
        return Decimal(str(payment_amount)) == Decimal(int(expected_pesos))
    except (InvalidOperation, ValueError, TypeError):
        return False


def _reconcile_compra_with_mp_payment(
    conn,
    compra_id: str,
    payment: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    """Aplica de forma atómica e idempotente el estado real reportado por Mercado Pago."""
    ext_ref = str(payment.get("external_reference") or "").strip()
    if ext_ref != str(compra_id):
        return {
            "changed": False,
            "reason": "external_reference_mismatch",
            "message": "El pago no corresponde a esta compra.",
        }

    mp_payment_id = str(payment.get("id") or "").strip()
    mp_status = str(payment.get("status") or "").strip().lower()
    currency_id = str(payment.get("currency_id") or "").strip().upper()
    tx_amount = payment.get("transaction_amount")

    if not mp_payment_id:
        return {"changed": False, "reason": "missing_payment_id", "message": "Pago sin identificador."}

    now = utc_now_iso()

    with atomic_transaction(conn):
        compra = conn.execute("SELECT * FROM compras WHERE id = ?", (compra_id,)).fetchone()
        if not compra:
            return {"changed": False, "reason": "compra_not_found", "message": "Compra no encontrada."}

        user_id = int(compra["user_id"])
        pesos = int(compra["pesos"])
        fichas = int(compra["fichas"])
        current_state = compra["estado"]

        # 1. PAGO APROBADO -> Validar moneda MXN, monto exacto e idempotencia
        if mp_status == "approved":
            if currency_id != "MXN" or not _amounts_match_exact(tx_amount, pesos):
                if current_state == "pendiente":
                    conn.execute(
                        "UPDATE compras SET estado = 'rechazada', updated_at = ? WHERE id = ? AND estado = 'pendiente'",
                        (now, compra_id),
                    )
                return {
                    "changed": current_state == "pendiente",
                    "reason": "amount_or_currency_mismatch",
                    "message": "El monto o la moneda del pago no coinciden con el paquete solicitado.",
                }

            if current_state == "acreditada":
                return {
                    "changed": False,
                    "reason": "already_accredited",
                    "message": "Esta compra ya fue acreditada previamente.",
                }

            if current_state == "devuelta":
                return {
                    "changed": False,
                    "reason": "already_refunded",
                    "message": "Esta compra ya fue devuelta y no puede volver a acreditarse.",
                }

            # Verificar que este mp_payment_id no haya sido acreditado en ninguna otra compra
            dup = conn.execute(
                "SELECT id FROM compras WHERE mp_payment_id = ?", (mp_payment_id,)
            ).fetchone()
            if dup and dup["id"] != compra_id:
                return {
                    "changed": False,
                    "reason": "duplicate_mp_payment_id",
                    "message": "Este identificador de pago ya fue utilizado.",
                }

            # Verificar límite máximo diario antes de acreditar
            accredited_today = _get_daily_accredited_mxn(conn, user_id)
            if accredited_today + pesos > settings.mp_max_diario_mxn:
                return {
                    "changed": False,
                    "reason": "daily_limit_exceeded",
                    "message": f"Se alcanzó el límite diario de ${settings.mp_max_diario_mxn} MXN.",
                }

            cur = conn.execute(
                """
                UPDATE compras
                SET estado = 'acreditada',
                    mp_payment_id = ?,
                    accredited_at = ?,
                    updated_at = ?
                WHERE id = ? AND estado IN ('pendiente', 'rechazada')
                """,
                (mp_payment_id, now, now, compra_id),
            )
            if cur.rowcount != 1:
                return {"changed": False, "reason": "noop", "message": "Sin cambios."}

            conn.execute("UPDATE users SET fichas = fichas + ? WHERE id = ?", (fichas, user_id))
            user_row = conn.execute("SELECT fichas FROM users WHERE id = ?", (user_id,)).fetchone()
            new_balance = int(user_row["fichas"])
            _record_ledger(
                conn,
                user_id=user_id,
                tipo="compra_mp",
                delta=fichas,
                saldo_despues=new_balance,
                referencia=compra_id,
                detalle=f"Compra Checkout Pro (${pesos} MXN -> +{fichas:,} fichas, pago #{mp_payment_id})",
            )
            return {
                "changed": True,
                "reason": "accredited",
                "message": f"¡Pago aprobado! Se acreditaron +{fichas:,} fichas a tu cuenta.",
            }

        # 2. DEVOLUCIÓN O CONTRACARGO -> Retirar fichas si había sido acreditada
        if mp_status in ("refunded", "charged_back"):
            if current_state == "devuelta":
                return {
                    "changed": False,
                    "reason": "already_refunded",
                    "message": "El reverso de fichas ya había sido aplicado.",
                }

            if current_state == "acreditada":
                if compra["mp_payment_id"] and str(compra["mp_payment_id"]) != mp_payment_id:
                    return {
                        "changed": False,
                        "reason": "payment_id_mismatch_on_refund",
                        "message": "El pago devuelto no coincide con el pago acreditado.",
                    }
                cur = conn.execute(
                    """
                    UPDATE compras
                    SET estado = 'devuelta',
                        mp_payment_id = COALESCE(mp_payment_id, ?),
                        refunded_at = ?,
                        updated_at = ?
                    WHERE id = ? AND estado = 'acreditada'
                    """,
                    (mp_payment_id, now, now, compra_id),
                )
                if cur.rowcount == 1:
                    conn.execute(
                        "UPDATE users SET fichas = fichas - ? WHERE id = ?", (fichas, user_id)
                    )
                    user_row = conn.execute(
                        "SELECT fichas FROM users WHERE id = ?", (user_id,)
                    ).fetchone()
                    new_balance = int(user_row["fichas"])
                    _record_ledger(
                        conn,
                        user_id=user_id,
                        tipo="contracargo_mp",
                        delta=-fichas,
                        saldo_despues=new_balance,
                        referencia=compra_id,
                        detalle=f"Retiro de fichas por pago {mp_status} (#{mp_payment_id})",
                    )
                    return {
                        "changed": True,
                        "reason": "refunded_withdrawn",
                        "message": f"Pago devuelto/contracargo ({mp_status}): se retiraron {fichas:,} fichas.",
                    }

            # Si nunca se acreditó, marcar como devuelta sin tocar saldo
            conn.execute(
                """
                UPDATE compras
                SET estado = 'devuelta', refunded_at = ?, updated_at = ?
                WHERE id = ? AND estado IN ('pendiente', 'rechazada')
                """,
                (now, now, compra_id),
            )
            return {
                "changed": True,
                "reason": "refunded_unaccredited",
                "message": "El pago figura como devuelto; no se acreditaron fichas.",
            }

        # 3. PAGO RECHAZADO O CANCELADO -> No acreditar
        if mp_status in ("rejected", "cancelled"):
            if current_state == "pendiente":
                conn.execute(
                    "UPDATE compras SET estado = 'rechazada', updated_at = ? WHERE id = ? AND estado = 'pendiente'",
                    (now, compra_id),
                )
                return {
                    "changed": True,
                    "reason": "rejected",
                    "message": "El pago fue rechazado o cancelado en Mercado Pago. No se acreditaron fichas.",
                }
            return {
                "changed": False,
                "reason": "rejected",
                "message": "El pago figura como rechazado.",
            }

        # 4. PENDIENTE / EN PROCESO
        return {
            "changed": False,
            "reason": f"mp_status_{mp_status}",
            "message": f"El pago sigue en estado '{mp_status}' en Mercado Pago.",
        }


# ============================================================================
# Fábrica de Aplicación FastAPI
# ============================================================================


def create_app(
    settings: Optional[Settings] = None,
    mp_client: Optional[MercadoPagoGateway] = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    init_db(cfg.database_path)
    gateway = mp_client or HttpMercadoPagoClient(base_url=cfg.mp_api_base_url)

    application = FastAPI(
        title="Royal Stake MX · Casino Escolar",
        description="Casino escolar de fichas virtuales (solo entretenimiento, sin retiros) con Checkout Pro.",
        version="1.0.0",
        # SEC-08: no publicar el mapa completo de la API (/docs, /redoc, /openapi.json).
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    login_fail_user = _Throttle(max_hits=5, window_seconds=15 * 60)
    login_fail_ip = _Throttle(max_hits=20, window_seconds=15 * 60)
    register_ip = _Throttle(max_hits=5, window_seconds=60 * 60)
    dummy_hash = hash_password(secrets.token_hex(8))
    application.state.settings = cfg
    application.state.mp_client = gateway

    def get_settings(request: Request) -> Settings:
        return request.app.state.settings

    def get_mp_gateway(request: Request) -> MercadoPagoGateway:
        return request.app.state.mp_client

    def get_optional_user(
        request: Request, s: Settings = Depends(get_settings)
    ) -> Optional[dict[str, Any]]:
        token = request.cookies.get(COOKIE_NAME)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header.split(" ", 1)[1].strip()
        claims = verify_session_token(token, s.app_secret_key)
        if claims is None:
            return None
        uid, sv = claims
        conn = get_connection(s.database_path)
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            # SEC-03: un token emitido antes del último logout ya no sirve.
            if not row or int(row["session_version"]) != sv:
                return None
            return _format_user(row)
        finally:
            conn.close()

    def require_user(
        user: Optional[dict[str, Any]] = Depends(get_optional_user),
    ) -> dict[str, Any]:
        if not user:
            raise HTTPException(
                status_code=401, detail="Inicia sesión o regístrate para continuar."
            )
        return user

    # ------------------------------------------------------------------------
    # AUTENTICACIÓN Y BONO GRATUITO ESCOLAR (SIN RETIROS)
    # ------------------------------------------------------------------------

    @application.post("/api/auth/register")
    def register(
        payload: AuthPayload,
        request: Request,
        response: Response,
        s: Settings = Depends(get_settings),
    ):
        ip = _client_ip(request, s)
        if register_ip.blocked(ip):
            raise HTTPException(status_code=429, detail="Demasiados registros desde tu red. Intenta más tarde.")
        username = payload.username.strip()
        if len(payload.password) < 8:
            raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 8 caracteres.")
        if not USERNAME_RE.match(username):
            raise HTTPException(
                status_code=400,
                detail="El usuario solo puede contener letras, números o guion bajo (3 a 24 caracteres).",
            )
        pw_hash = hash_password(payload.password)
        now = utc_now_iso()
        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                exists = conn.execute(
                    "SELECT id FROM users WHERE username = ?", (username,)
                ).fetchone()
                if exists:
                    raise HTTPException(status_code=409, detail="Ese nombre de usuario ya existe.")
                cur = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, fichas, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (username, pw_hash, s.fichas_bienvenida, now),
                )
                uid = int(cur.lastrowid)
                if s.fichas_bienvenida > 0:
                    _record_ledger(
                        conn,
                        user_id=uid,
                        tipo="bienvenida",
                        delta=s.fichas_bienvenida,
                        saldo_despues=s.fichas_bienvenida,
                        detalle="Bono de bienvenida escolar (fichas virtuales sin valor en dinero)",
                    )
                user_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        finally:
            conn.close()

        register_ip.hit(ip)
        token = create_session_token(uid, s.app_secret_key)
        response.set_cookie(
            key=COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=s.es_https,
            max_age=86400 * 7,
        )
        return {"user": _format_user(user_row), "token": token}

    @application.post("/api/auth/login")
    def login(
        payload: AuthPayload,
        request: Request,
        response: Response,
        s: Settings = Depends(get_settings),
    ):
        user_key = payload.username.strip().lower()
        ip = _client_ip(request, s)
        if login_fail_user.blocked(user_key) or login_fail_ip.blocked(ip):
            raise HTTPException(
                status_code=429,
                detail="Demasiados intentos fallidos. Espera 15 minutos antes de volver a intentar.",
            )
        conn = get_connection(s.database_path)
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ?", (payload.username.strip(),)
            ).fetchone()
        finally:
            conn.close()

        # Comparar contra un hash falso si el usuario no existe: mismo tiempo de respuesta.
        ok = verify_password(payload.password, row["password_hash"] if row else dummy_hash)
        if not row or not ok:
            login_fail_user.hit(user_key)
            login_fail_ip.hit(ip)
            raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")
        login_fail_user.reset(user_key)

        uid = int(row["id"])
        token = create_session_token(uid, s.app_secret_key, session_version=int(row["session_version"]))
        response.set_cookie(
            key=COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=s.es_https,
            max_age=86400 * 7,
        )
        return {"user": _format_user(row), "token": token}

    @application.post("/api/auth/logout")
    def logout(
        response: Response,
        user: Optional[dict[str, Any]] = Depends(get_optional_user),
        s: Settings = Depends(get_settings),
    ):
        if user:
            # SEC-03: invalidar en servidor TODOS los tokens emitidos (también los robados/copiados).
            conn = get_connection(s.database_path)
            try:
                with atomic_transaction(conn):
                    conn.execute(
                        "UPDATE users SET session_version = session_version + 1 WHERE id = ?",
                        (user["id"],),
                    )
            finally:
                conn.close()
        response.delete_cookie(COOKIE_NAME)
        return {"ok": True}

    @application.get("/api/auth/me")
    def me(user: Optional[dict[str, Any]] = Depends(get_optional_user)):
        return {"authenticated": user is not None, "user": user}

    @application.post("/api/auth/bono-gratis")
    def claim_free_school_chips(
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        """Otorga fichas gratuitas de recarga escolar cuando el saldo es bajo (< 100 fichas).
        Demuestra que las fichas de regalo y las compradas viven en el mismo saldo sin retiros.
        """
        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                row = conn.execute(
                    "SELECT fichas, ultimo_bono_gratis FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                saldo_actual = int(row["fichas"])
                # SEC-05: el bono se podía reclamar sin límite; ahora 1 vez cada 24 h.
                if row["ultimo_bono_gratis"]:
                    siguiente = datetime.fromisoformat(row["ultimo_bono_gratis"]) + BONO_COOLDOWN
                    if datetime.now(timezone.utc) < siguiente:
                        raise HTTPException(
                            status_code=429,
                            detail="El bono escolar solo se puede reclamar una vez cada 24 horas.",
                        )
                if saldo_actual >= 100:
                    raise HTTPException(
                        status_code=400,
                        detail="El bono escolar gratuito (+250 fichas) se habilita cuando tienes menos de 100 fichas.",
                    )
                bono = 250
                nuevo_saldo = saldo_actual + bono
                now = utc_now_iso()
                conn.execute(
                    "UPDATE users SET fichas = ?, ultimo_bono_gratis = ? WHERE id = ?",
                    (nuevo_saldo, now, user["id"]),
                )
                _record_ledger(
                    conn,
                    user_id=user["id"],
                    tipo="bono_escolar",
                    delta=bono,
                    saldo_despues=nuevo_saldo,
                    detalle="Recarga gratuita escolar (+250 fichas virtuales)",
                )
            return {
                "fichas": nuevo_saldo,
                "bono": bono,
                "message": "¡Recibiste +250 fichas gratuitas de recarga escolar!",
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # JUEGO 1: BLACKJACK ORIGINALS (100% SERVIDOR)
    # ------------------------------------------------------------------------

    @application.get("/api/games/blackjack/active")
    def blackjack_active(
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        conn = get_connection(s.database_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM blackjack_hands
                WHERE user_id = ? AND status = 'playing'
                ORDER BY created_at DESC LIMIT 1
                """,
                (user["id"],),
            ).fetchone()
            if not row:
                return {"active": False, "hand": None, "fichas": user["fichas"]}
            p_cards = json.loads(row["player_cards_json"])
            d_cards = json.loads(row["dealer_cards_json"])
            return {
                "active": True,
                "hand": serialize_blackjack_hand(dict(row), p_cards, d_cards),
                "fichas": user["fichas"],
            }
        finally:
            conn.close()

    @application.post("/api/games/blackjack/start")
    def blackjack_start(
        payload: BlackjackStartPayload,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        bet = int(payload.bet)
        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                existing = conn.execute(
                    "SELECT id FROM blackjack_hands WHERE user_id = ? AND status = 'playing'",
                    (user["id"],),
                ).fetchone()
                if existing:
                    raise HTTPException(
                        status_code=400,
                        detail="Ya tienes una mano activa en curso. Termínala antes de repartir otra.",
                    )

                u_row = conn.execute(
                    "SELECT fichas FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                saldo = int(u_row["fichas"])
                if saldo < bet:
                    raise HTTPException(
                        status_code=400, detail="Saldo de fichas insuficiente para esa apuesta."
                    )

                # Descontar apuesta inmediatamente en servidor
                nuevo_saldo = saldo - bet
                conn.execute("UPDATE users SET fichas = ? WHERE id = ?", (nuevo_saldo, user["id"]))

                shoe = create_shuffled_shoe(num_decks=4)
                player_cards = [shoe.pop(), shoe.pop()]
                dealer_cards = [shoe.pop(), shoe.pop()]

                hand_id = f"bj_{secrets.token_hex(10)}"
                now = utc_now_iso()

                _record_ledger(
                    conn,
                    user_id=user["id"],
                    tipo="blackjack_apuesta",
                    delta=-bet,
                    saldo_despues=nuevo_saldo,
                    referencia=hand_id,
                    detalle=f"Apuesta Blackjack Originals ({bet:,} fichas)",
                )

                p_bj = is_natural_blackjack(player_cards)
                d_bj = is_natural_blackjack(dealer_cards)

                status = "playing"
                payout = 0
                if p_bj and d_bj:
                    status = "push"
                    payout = bet
                elif p_bj:
                    status = "player_blackjack"
                    payout = bet + int(round(bet * 1.5))  # Pago 3:2
                elif d_bj:
                    status = "dealer_win"
                    payout = 0

                if status != "playing" and payout > 0:
                    nuevo_saldo += payout
                    conn.execute(
                        "UPDATE users SET fichas = ? WHERE id = ?", (nuevo_saldo, user["id"])
                    )
                    _record_ledger(
                        conn,
                        user_id=user["id"],
                        tipo="blackjack_premio",
                        delta=payout,
                        saldo_despues=nuevo_saldo,
                        referencia=hand_id,
                        detalle=f"Resultado inicial Blackjack ({status}): +{payout:,} fichas",
                    )

                conn.execute(
                    """
                    INSERT INTO blackjack_hands (
                        id, user_id, bet, deck_json, player_cards_json, dealer_cards_json,
                        status, doubled, payout, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        hand_id,
                        user["id"],
                        bet,
                        json.dumps(shoe),
                        json.dumps(player_cards),
                        json.dumps(dealer_cards),
                        status,
                        payout,
                        now,
                        now,
                    ),
                )
                saved = conn.execute(
                    "SELECT * FROM blackjack_hands WHERE id = ?", (hand_id,)
                ).fetchone()

            return {
                "hand": serialize_blackjack_hand(dict(saved), player_cards, dealer_cards),
                "fichas": nuevo_saldo,
            }
        finally:
            conn.close()

    @application.post("/api/games/blackjack/action")
    def blackjack_action(
        payload: BlackjackActionPayload,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                row = conn.execute(
                    "SELECT * FROM blackjack_hands WHERE id = ?", (payload.hand_id,)
                ).fetchone()
                if not row or int(row["user_id"]) != user["id"]:
                    raise HTTPException(status_code=404, detail="Mano de Blackjack no encontrada.")
                if row["status"] != "playing":
                    raise HTTPException(status_code=400, detail="Esta mano ya concluyó.")

                deck: list[dict[str, str]] = json.loads(row["deck_json"])
                player_cards: list[dict[str, str]] = json.loads(row["player_cards_json"])
                dealer_cards: list[dict[str, str]] = json.loads(row["dealer_cards_json"])
                bet = int(row["bet"])
                doubled = int(row["doubled"])

                u_row = conn.execute(
                    "SELECT fichas FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                saldo = int(u_row["fichas"])

                status = "playing"
                payout = 0

                if payload.action == "double":
                    if len(player_cards) != 2 or doubled:
                        raise HTTPException(
                            status_code=400, detail="Solo puedes doblar con tus primeras 2 cartas."
                        )
                    if saldo < bet:
                        raise HTTPException(
                            status_code=400,
                            detail="No tienes suficientes fichas para doblar la apuesta.",
                        )
                    saldo -= bet
                    doubled = 1
                    conn.execute("UPDATE users SET fichas = ? WHERE id = ?", (saldo, user["id"]))
                    _record_ledger(
                        conn,
                        user_id=user["id"],
                        tipo="blackjack_apuesta",
                        delta=-bet,
                        saldo_despues=saldo,
                        referencia=row["id"],
                        detalle=f"Doblar apuesta Blackjack (-{bet:,} fichas)",
                    )
                    player_cards.append(deck.pop())
                    p_val, _ = blackjack_hand_value(player_cards)
                    if p_val > 21:
                        status = "player_bust"
                        payout = 0
                    else:
                        dealer_cards = play_dealer_turn(dealer_cards, deck)
                        status, payout = evaluate_blackjack_showdown(
                            player_cards, dealer_cards, bet * 2
                        )

                elif payload.action == "hit":
                    player_cards.append(deck.pop())
                    p_val, _ = blackjack_hand_value(player_cards)
                    if p_val > 21:
                        status = "player_bust"
                        payout = 0
                    elif p_val == 21:
                        # Auto-plantarse en 21 como en Stake Originals
                        total_bet = bet * 2 if doubled else bet
                        dealer_cards = play_dealer_turn(dealer_cards, deck)
                        status, payout = evaluate_blackjack_showdown(
                            player_cards, dealer_cards, total_bet
                        )

                elif payload.action == "stand":
                    total_bet = bet * 2 if doubled else bet
                    dealer_cards = play_dealer_turn(dealer_cards, deck)
                    status, payout = evaluate_blackjack_showdown(
                        player_cards, dealer_cards, total_bet
                    )

                if status != "playing" and payout > 0:
                    saldo += payout
                    conn.execute("UPDATE users SET fichas = ? WHERE id = ?", (saldo, user["id"]))
                    _record_ledger(
                        conn,
                        user_id=user["id"],
                        tipo="blackjack_premio",
                        delta=payout,
                        saldo_despues=saldo,
                        referencia=row["id"],
                        detalle=f"Premio Blackjack ({status}): +{payout:,} fichas",
                    )

                now = utc_now_iso()
                conn.execute(
                    """
                    UPDATE blackjack_hands
                    SET deck_json = ?, player_cards_json = ?, dealer_cards_json = ?,
                        status = ?, doubled = ?, payout = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(deck),
                        json.dumps(player_cards),
                        json.dumps(dealer_cards),
                        status,
                        doubled,
                        payout,
                        now,
                        row["id"],
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM blackjack_hands WHERE id = ?", (row["id"],)
                ).fetchone()

            return {
                "hand": serialize_blackjack_hand(dict(updated), player_cards, dealer_cards),
                "fichas": saldo,
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # JUEGO 2: TRAGAPERRAS 5x3 "CYBER OLYMPUS SLOTS" (100% SERVIDOR)
    # ------------------------------------------------------------------------

    @application.get("/api/games/slots/paytable")
    def slots_paytable():
        return get_slots_paytable()

    @application.post("/api/games/slots/spin")
    def slots_spin(
        payload: SlotsSpinPayload,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        bet = int(payload.bet)
        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                u_row = conn.execute(
                    "SELECT fichas FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                saldo = int(u_row["fichas"])
                if saldo < bet:
                    raise HTTPException(
                        status_code=400, detail="Saldo de fichas insuficiente para girar."
                    )

                spin_id = f"slot_{secrets.token_hex(8)}"
                saldo -= bet
                result = spin_slots_5x3(bet)
                payout = int(result["total_payout"])
                saldo += payout

                conn.execute("UPDATE users SET fichas = ? WHERE id = ?", (saldo, user["id"]))
                _record_ledger(
                    conn,
                    user_id=user["id"],
                    tipo="slots_giro",
                    delta=-bet,
                    saldo_despues=saldo - payout,
                    referencia=spin_id,
                    detalle=f"Giro Tragaperras 5x3 ({bet:,} fichas)",
                )
                if payout > 0:
                    _record_ledger(
                        conn,
                        user_id=user["id"],
                        tipo="slots_premio",
                        delta=payout,
                        saldo_despues=saldo,
                        referencia=spin_id,
                        detalle=f"Premio Tragaperras ({result['multiplier']}x): +{payout:,} fichas",
                    )

            return {"spin": result, "fichas": saldo}
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # JUEGO 3: APUESTAS DEPORTIVAS Y SIMULADOR EN SERVIDOR
    # ------------------------------------------------------------------------

    @application.get("/api/games/sports/events")
    def sports_events():
        return {"events": SPORTS_CATALOG}

    @application.post("/api/games/sports/bet")
    def sports_place_bet(
        payload: SportsBetPayload,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        apuesta = int(payload.apuesta)
        seen_events: set[str] = set()
        enriched_legs: list[dict[str, Any]] = []
        momio_acumulado = 1.0

        for sel in payload.selecciones:
            if sel.event_id in seen_events:
                raise HTTPException(
                    status_code=400,
                    detail="Un boleto Parlay no puede incluir dos mercados del mismo partido.",
                )
            seen_events.add(sel.event_id)

            event = SPORTS_INDEX.get(sel.event_id)
            if not event:
                raise HTTPException(status_code=404, detail=f"Partido '{sel.event_id}' no existe.")
            market = event["markets"].get(sel.market_key)
            if not market:
                raise HTTPException(
                    status_code=400, detail=f"Mercado '{sel.market_key}' inválido."
                )

            odds = float(market["odds"])
            momio_acumulado *= odds
            enriched_legs.append(
                {
                    "event_id": event["id"],
                    "league": event["league"],
                    "match": f"{event['home_team']} vs {event['away_team']}",
                    "market_key": sel.market_key,
                    "selection_label": market["label"],
                    "market_group": market["group"],
                    "odds": odds,
                }
            )

        momio_total = round(momio_acumulado, 2)
        if momio_total > 250.0:
            raise HTTPException(
                status_code=400, detail="El momio combinado máximo permitido es 250.00x."
            )
        retorno_potencial = max(apuesta, int(round(apuesta * momio_total)))
        tipo = "parlay" if len(enriched_legs) > 1 else "sencilla"
        bet_id = f"bet_{secrets.token_hex(10)}"
        now = utc_now_iso()

        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                u_row = conn.execute(
                    "SELECT fichas FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                saldo = int(u_row["fichas"])
                if saldo < apuesta:
                    raise HTTPException(
                        status_code=400, detail="No tienes suficientes fichas para esta apuesta."
                    )

                nuevo_saldo = saldo - apuesta
                conn.execute("UPDATE users SET fichas = ? WHERE id = ?", (nuevo_saldo, user["id"]))
                _record_ledger(
                    conn,
                    user_id=user["id"],
                    tipo="deportes_apuesta",
                    delta=-apuesta,
                    saldo_despues=nuevo_saldo,
                    referencia=bet_id,
                    detalle=f"Boleto deportivo {tipo} ({len(enriched_legs)} sel. @ {momio_total}x)",
                )
                conn.execute(
                    """
                    INSERT INTO sports_bets (
                        id, user_id, tipo, apuesta, momio_total, retorno_potencial,
                        selecciones_json, estado, premio, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pendiente', 0, ?)
                    """,
                    (
                        bet_id,
                        user["id"],
                        tipo,
                        apuesta,
                        momio_total,
                        retorno_potencial,
                        json.dumps(enriched_legs),
                        now,
                    ),
                )

            return {
                "bet": {
                    "id": bet_id,
                    "tipo": tipo,
                    "apuesta": apuesta,
                    "momio_total": momio_total,
                    "retorno_potencial": retorno_potencial,
                    "selecciones": enriched_legs,
                    "estado": "pendiente",
                    "premio": 0,
                    "created_at": now,
                },
                "fichas": nuevo_saldo,
            }
        finally:
            conn.close()

    @application.get("/api/games/sports/my-bets")
    def sports_my_bets(
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        conn = get_connection(s.database_path)
        try:
            rows = conn.execute(
                "SELECT * FROM sports_bets WHERE user_id = ? ORDER BY created_at DESC LIMIT 30",
                (user["id"],),
            ).fetchall()
            bets = [
                {
                    "id": r["id"],
                    "tipo": r["tipo"],
                    "apuesta": int(r["apuesta"]),
                    "momio_total": float(r["momio_total"]),
                    "retorno_potencial": int(r["retorno_potencial"]),
                    "selecciones": json.loads(r["selecciones_json"]),
                    "resultados": json.loads(r["resultados_json"]) if r["resultados_json"] else None,
                    "estado": r["estado"],
                    "premio": int(r["premio"]),
                    "created_at": r["created_at"],
                    "settled_at": r["settled_at"],
                }
                for r in rows
            ]
            return {"bets": bets}
        finally:
            conn.close()

    @application.post("/api/games/sports/simulate/{bet_id}")
    def sports_simulate_ticket(
        bet_id: str,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        """El SERVIDOR simula los partidos del boleto con RNG seguro y liquida la apuesta."""
        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                row = conn.execute(
                    "SELECT * FROM sports_bets WHERE id = ?", (bet_id,)
                ).fetchone()
                if not row or int(row["user_id"]) != user["id"]:
                    raise HTTPException(status_code=404, detail="Boleto deportivo no encontrado.")
                if row["estado"] != "pendiente":
                    raise HTTPException(
                        status_code=400, detail="Este boleto deportivo ya fue resuelto."
                    )

                selecciones = json.loads(row["selecciones_json"])
                simulated_legs: list[dict[str, Any]] = []
                all_won = True

                for leg in selecciones:
                    event = SPORTS_INDEX.get(leg["event_id"])
                    if not event:
                        all_won = False
                        continue
                    sim = simulate_sport_event(event)
                    won_leg = leg["market_key"] in sim["winning_markets"]
                    if not won_leg:
                        all_won = False
                    simulated_legs.append(
                        {
                            **leg,
                            "ganada": won_leg,
                            "marcador": sim["summary"],
                            "timeline": sim["timeline"],
                        }
                    )

                estado_final = "ganada" if all_won else "perdida"
                premio = int(row["retorno_potencial"]) if all_won else 0
                now = utc_now_iso()

                conn.execute(
                    """
                    UPDATE sports_bets
                    SET estado = ?, premio = ?, resultados_json = ?, settled_at = ?
                    WHERE id = ? AND estado = 'pendiente'
                    """,
                    (estado_final, premio, json.dumps(simulated_legs), now, bet_id),
                )

                u_row = conn.execute(
                    "SELECT fichas FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                saldo = int(u_row["fichas"])
                if premio > 0:
                    saldo += premio
                    conn.execute("UPDATE users SET fichas = ? WHERE id = ?", (saldo, user["id"]))
                    _record_ledger(
                        conn,
                        user_id=user["id"],
                        tipo="deportes_premio",
                        delta=premio,
                        saldo_despues=saldo,
                        referencia=bet_id,
                        detalle=f"Boleto deportivo ganador (+{premio:,} fichas)",
                    )

            return {
                "bet_id": bet_id,
                "estado": estado_final,
                "premio": premio,
                "resultados": simulated_legs,
                "fichas": saldo,
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # HISTORIAL Y ACTIVIDAD EN VIVO
    # ------------------------------------------------------------------------

    @application.get("/api/ledger")
    def user_ledger(
        user: Optional[dict[str, Any]] = Depends(get_optional_user),
        s: Settings = Depends(get_settings),
    ):
        conn = get_connection(s.database_path)
        try:
            recent_rows = conn.execute(
                """
                SELECT m.tipo, m.delta, m.detalle, m.created_at, u.username
                FROM movimientos_fichas m
                JOIN users u ON u.id = m.user_id
                WHERE m.tipo IN (
                    'blackjack_premio', 'slots_premio', 'deportes_premio',
                    'blackjack_apuesta', 'slots_giro', 'deportes_apuesta'
                )
                ORDER BY m.id DESC LIMIT 15
                """
            ).fetchall()
            live_feed = [
                {
                    "jugador": r["username"][:3] + "***",
                    "tipo": r["tipo"],
                    "delta": int(r["delta"]),
                    "detalle": r["detalle"],
                    "created_at": r["created_at"],
                }
                for r in recent_rows
            ]

            personal = []
            if user:
                p_rows = conn.execute(
                    """
                    SELECT id, tipo, delta, saldo_despues, referencia, detalle, created_at
                    FROM movimientos_fichas
                    WHERE user_id = ?
                    ORDER BY id DESC LIMIT 40
                    """,
                    (user["id"],),
                ).fetchall()
                personal = [dict(r) for r in p_rows]

            return {"live_feed": live_feed, "personal": personal}
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # MERCADO PAGO CHECKOUT PRO MÉXICO (SOLO ENTRADA DE DINERO, CERO RETIROS)
    # ------------------------------------------------------------------------

    @application.get("/api/pagos/config")
    def pagos_config(
        user: Optional[dict[str, Any]] = Depends(get_optional_user),
        s: Settings = Depends(get_settings),
    ):
        usado_hoy = 0
        if user:
            conn = get_connection(s.database_path)
            try:
                usado_hoy = _get_daily_used_mxn(conn, user["id"])
            finally:
                conn.close()

        return {
            "compras_habilitadas": s.compras_habilitadas,
            "modo": s.mp_modo,
            "es_modo_prueba": s.es_modo_prueba,
            "fichas_por_peso": s.mp_fichas_por_peso,
            "paquetes": [
                {"pesos": p, "fichas": p * s.mp_fichas_por_peso} for p in s.mp_paquetes_mxn
            ],
            "max_diario_mxn": s.mp_max_diario_mxn,
            "max_intentos_hora": s.mp_max_intentos_hora,
            "usado_hoy_mxn": usado_hoy,
            "disponible_hoy_mxn": max(0, s.mp_max_diario_mxn - usado_hoy),
            "es_https": s.es_https,
            "leyenda_obligatoria": LEYENDA_OBLIGATORIA,
        }

    @application.post("/api/pagos/crear")
    def pagos_crear(
        payload: CrearCompraPayload,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
        mp: MercadoPagoGateway = Depends(get_mp_gateway),
    ):
        if not s.compras_habilitadas:
            raise HTTPException(
                status_code=503,
                detail="La compra de fichas está desactivada (MP_ACCESS_TOKEN no configurado).",
            )

        if not payload.acepta_terminos:
            raise HTTPException(
                status_code=400,
                detail="Debes marcar la casilla obligatoria aceptando las condiciones y mayoría de edad (+18).",
            )

        if payload.pesos not in s.mp_paquetes_mxn:
            raise HTTPException(
                status_code=400,
                detail=f"Paquete no válido. Paquetes permitidos (MXN): {s.mp_paquetes_mxn}.",
            )

        pesos = int(payload.pesos)
        fichas = pesos * s.mp_fichas_por_peso
        compra_id = f"cmp_{secrets.token_hex(12)}"
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        one_hour_ago_iso = (now_dt - timedelta(hours=1)).isoformat()

        conn = get_connection(s.database_path)
        try:
            with atomic_transaction(conn):
                # 1. Limitar intentos de compra por hora por usuario
                rate_row = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM compras
                    WHERE user_id = ? AND created_at >= ?
                    """,
                    (user["id"], one_hour_ago_iso),
                ).fetchone()
                if int(rate_row["cnt"]) >= s.mp_max_intentos_hora:
                    raise HTTPException(
                        status_code=429,
                        detail=(
                            f"Has alcanzado el límite de {s.mp_max_intentos_hora} intentos "
                            "de compra por hora. Espera un momento o revisa tus compras pendientes."
                        ),
                    )

                # 2. Respetar máximo diario en pesos MXN por cuenta
                usado_hoy = _get_daily_used_mxn(conn, user["id"])
                if usado_hoy + pesos > s.mp_max_diario_mxn:
                    disponible = max(0, s.mp_max_diario_mxn - usado_hoy)
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Esta compra supera tu máximo diario de ${s.mp_max_diario_mxn} MXN. "
                            f"Disponible hoy: ${disponible} MXN."
                        ),
                    )

                # 3. Registrar compra pendiente con ID aleatorio
                conn.execute(
                    """
                    INSERT INTO compras (
                        id, user_id, pesos, fichas, estado, modo, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'pendiente', ?, ?, ?)
                    """,
                    (compra_id, user["id"], pesos, fichas, s.mp_modo, now_iso, now_iso),
                )

            # 4. Construir preferencia Checkout Pro
            pref_payload: dict[str, Any] = {
                "items": [
                    {
                        "id": f"paquete_{pesos}_mxn",
                        "title": f"{fichas:,} Fichas Virtuales - Royal Stake Escolar",
                        "description": "Fichas virtuales de entretenimiento (premios no canjeables por dinero)",
                        "quantity": 1,
                        "currency_id": "MXN",
                        "unit_price": float(pesos),
                    }
                ],
                "external_reference": compra_id,
                "back_urls": {
                    "success": f"{s.public_base_url}/?compra_id={compra_id}&retorno=success",
                    "pending": f"{s.public_base_url}/?compra_id={compra_id}&retorno=pending",
                    "failure": f"{s.public_base_url}/?compra_id={compra_id}&retorno=failure",
                },
            }

            # Regla estricta: notification_url + auto_return SOLO si la URL pública es https
            if s.es_https:
                pref_payload["auto_return"] = "approved"
                pref_payload["notification_url"] = f"{s.public_base_url}/api/pagos/webhook"

            try:
                mp_pref = mp.create_preference(pref_payload, s.mp_access_token)
            except MercadoPagoAPIError as exc:
                with atomic_transaction(conn):
                    conn.execute(
                        "DELETE FROM compras WHERE id = ? AND estado = 'pendiente' AND mp_preference_id IS NULL",
                        (compra_id,),
                    )
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

            pref_id = str(mp_pref.get("id") or "")
            checkout_url = (
                mp_pref.get("sandbox_init_point")
                if s.es_modo_prueba
                else mp_pref.get("init_point")
            )
            if not checkout_url:
                raise HTTPException(
                    status_code=502,
                    detail="Mercado Pago no devolvió la URL de redirección Checkout Pro.",
                )

            with atomic_transaction(conn):
                conn.execute(
                    """
                    UPDATE compras
                    SET mp_preference_id = ?, checkout_url = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (pref_id, checkout_url, utc_now_iso(), compra_id),
                )
                saved = conn.execute("SELECT * FROM compras WHERE id = ?", (compra_id,)).fetchone()

            return {
                "compra": _format_compra(saved),
                "checkout_url": checkout_url,
                "es_modo_prueba": s.es_modo_prueba,
            }
        finally:
            conn.close()

    @application.get("/api/pagos/mis-compras")
    def pagos_mis_compras(
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
    ):
        conn = get_connection(s.database_path)
        try:
            rows = conn.execute(
                "SELECT * FROM compras WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
                (user["id"],),
            ).fetchall()
            usado_hoy = _get_daily_used_mxn(conn, user["id"])
            return {
                "compras": [_format_compra(r) for r in rows],
                "usado_hoy_mxn": usado_hoy,
                "disponible_hoy_mxn": max(0, s.mp_max_diario_mxn - usado_hoy),
            }
        finally:
            conn.close()

    @application.post("/api/pagos/retirar/{compra_id}")
    def pagos_retirar_compra(
        compra_id: str,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
        mp: MercadoPagoGateway = Depends(get_mp_gateway),
    ):
        """Retiro = devolución total en MP de UNA compra propia acreditada.
        Sale exactamente lo que pagó (mismo pago, mismo monto) y se descuentan sus fichas;
        las ganancias de juego nunca se convierten en dinero.
        """
        if not s.compras_habilitadas:
            raise HTTPException(status_code=503, detail="Pagos desactivados.")
        conn = get_connection(s.database_path)
        try:
            # 1. Reservar: descontar fichas y marcar 'devuelta' ANTES de llamar a MP,
            #    así dos peticiones simultáneas no pueden cobrar el mismo pago dos veces.
            with atomic_transaction(conn):
                compra = conn.execute(
                    "SELECT * FROM compras WHERE id = ? AND user_id = ?", (compra_id, user["id"])
                ).fetchone()
                if not compra:
                    raise HTTPException(status_code=404, detail="Compra no encontrada.")
                if compra["estado"] != "acreditada" or not compra["mp_payment_id"]:
                    raise HTTPException(status_code=400, detail="Solo se pueden retirar compras acreditadas.")
                fichas = int(compra["fichas"])
                saldo = int(conn.execute("SELECT fichas FROM users WHERE id = ?", (user["id"],)).fetchone()["fichas"])
                if saldo < fichas:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Para retirar ${compra['pesos']} MXN necesitas tener {fichas:,} fichas (tienes {saldo:,}).",
                    )
                now = utc_now_iso()
                conn.execute(
                    "UPDATE compras SET estado = 'devuelta', refunded_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, compra_id),
                )
                conn.execute("UPDATE users SET fichas = fichas - ? WHERE id = ?", (fichas, user["id"]))
                _record_ledger(
                    conn, user_id=user["id"], tipo="retiro_mp", delta=-fichas, saldo_despues=saldo - fichas,
                    referencia=compra_id, detalle=f"Retiro: devolución de ${compra['pesos']} MXN (pago #{compra['mp_payment_id']})",
                )

            # 2. Pedir la devolución a MP; si falla, deshacer la reserva.
            try:
                mp.refund_payment(str(compra["mp_payment_id"]), s.mp_access_token, f"retiro_{compra_id}")
            except MercadoPagoAPIError as exc:
                # Un timeout no dice si MP sí devolvió: preguntar antes de regresar fichas.
                try:
                    pago = mp.get_payment(str(compra["mp_payment_id"]), s.mp_access_token) or {}
                except MercadoPagoAPIError:
                    pago = {}
                if str(pago.get("status") or "").lower() in ("refunded", "charged_back"):
                    return {"fichas": saldo - fichas, "pesos": int(compra["pesos"]),
                            "message": f"Listo: Mercado Pago te devolverá ${compra['pesos']} MXN."}
                with atomic_transaction(conn):
                    conn.execute(
                        "UPDATE compras SET estado = 'acreditada', refunded_at = NULL, updated_at = ? WHERE id = ?",
                        (utc_now_iso(), compra_id),
                    )
                    conn.execute("UPDATE users SET fichas = fichas + ? WHERE id = ?", (fichas, user["id"]))
                    nuevo = int(conn.execute("SELECT fichas FROM users WHERE id = ?", (user["id"],)).fetchone()["fichas"])
                    _record_ledger(
                        conn, user_id=user["id"], tipo="retiro_revertido", delta=fichas, saldo_despues=nuevo,
                        referencia=compra_id, detalle="Mercado Pago no aceptó la devolución; fichas regresadas",
                    )
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

            saldo_final = int(conn.execute("SELECT fichas FROM users WHERE id = ?", (user["id"],)).fetchone()["fichas"])
            return {
                "fichas": saldo_final,
                "pesos": int(compra["pesos"]),
                "message": f"Listo: Mercado Pago te devolverá ${compra['pesos']} MXN al mismo medio de pago.",
            }
        finally:
            conn.close()

    @application.post("/api/pagos/verificar/{compra_id}")
    def pagos_verificar_compra(
        compra_id: str,
        user: dict[str, Any] = Depends(require_user),
        s: Settings = Depends(get_settings),
        mp: MercadoPagoGateway = Depends(get_mp_gateway),
    ):
        """El navegador SOLO pide 'revisa mi compra X'. El servidor consulta directo a Mercado Pago."""
        if not s.compras_habilitadas:
            raise HTTPException(
                status_code=503,
                detail="La verificación con Mercado Pago está desactivada (falta MP_ACCESS_TOKEN).",
            )

        conn = get_connection(s.database_path)
        try:
            compra = conn.execute("SELECT * FROM compras WHERE id = ?", (compra_id,)).fetchone()
            if not compra:
                raise HTTPException(status_code=404, detail="Compra no encontrada.")

            # Regla de aislamiento: un usuario NO puede ver ni verificar compras de otro
            if int(compra["user_id"]) != user["id"]:
                raise HTTPException(
                    status_code=403,
                    detail="Acceso denegado: no puedes ver ni verificar compras de otro usuario.",
                )

            selected_payment: Optional[dict[str, Any]] = None
            try:
                if compra["mp_payment_id"]:
                    selected_payment = mp.get_payment(
                        str(compra["mp_payment_id"]), s.mp_access_token
                    )

                if selected_payment is None:
                    candidates = mp.search_payments_by_reference(compra_id, s.mp_access_token)
                    # Priorizar un pago aprobado válido si hubo varios intentos con tarjeta en Checkout Pro
                    for cand in candidates:
                        if str(cand.get("status") or "").lower() == "approved":
                            selected_payment = cand
                            break
                    if selected_payment is None and candidates:
                        selected_payment = candidates[0]
            except MercadoPagoAPIError as exc:
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

            if selected_payment is None:
                u_row = conn.execute(
                    "SELECT fichas FROM users WHERE id = ?", (user["id"],)
                ).fetchone()
                return {
                    "compra": _format_compra(compra),
                    "fichas": int(u_row["fichas"]),
                    "verificacion": {
                        "changed": False,
                        "reason": "no_payment_yet",
                        "message": "Aún no se registra ningún pago completado en Mercado Pago para esta compra.",
                    },
                }

            outcome = _reconcile_compra_with_mp_payment(conn, compra_id, selected_payment, s)
            updated_compra = conn.execute(
                "SELECT * FROM compras WHERE id = ?", (compra_id,)
            ).fetchone()
            u_row = conn.execute(
                "SELECT fichas FROM users WHERE id = ?", (user["id"],)
            ).fetchone()

            return {
                "compra": _format_compra(updated_compra),
                "fichas": int(u_row["fichas"]),
                "verificacion": outcome,
            }
        finally:
            conn.close()

    @application.post("/api/pagos/webhook")
    async def pagos_webhook(
        request: Request,
        s: Settings = Depends(get_settings),
        mp: MercadoPagoGateway = Depends(get_mp_gateway),
    ):
        """Webhook público de Mercado Pago:
        1. Si hay MP_WEBHOOK_SECRET, valida firma HMAC-SHA256 x-signature sobre
           'id:{data.id};request-id:{x-request-id};ts:{ts};'.
        2. NO confía en el body del aviso: consulta el pago directo en GET /v1/payments/{id}.
        """
        if not s.compras_habilitadas:
            raise HTTPException(status_code=503, detail="Pagos desactivados.")

        body_json: dict[str, Any] = {}
        raw_bytes = await request.body()
        if raw_bytes:
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(parsed, dict):
                    body_json = parsed
            except Exception:
                body_json = {}

        query_data_id = request.query_params.get("data.id") or request.query_params.get("id")
        body_data = body_json.get("data") if isinstance(body_json.get("data"), dict) else {}
        body_data_id = body_data.get("id") if isinstance(body_data, dict) else None
        payment_id_raw = query_data_id if query_data_id is not None else body_data_id

        # Validar firma HMAC-SHA256 si MP_WEBHOOK_SECRET está configurado
        if s.mp_webhook_secret:
            sig_id = query_data_id if query_data_id is not None else payment_id_raw
            is_valid = verify_mp_webhook_signature(
                x_signature=request.headers.get("x-signature"),
                x_request_id=request.headers.get("x-request-id"),
                data_id=str(sig_id) if sig_id is not None else None,
                webhook_secret=s.mp_webhook_secret,
            )
            if not is_valid:
                raise HTTPException(status_code=401, detail="Firma de webhook x-signature inválida.")

        notif_type = (
            request.query_params.get("type")
            or request.query_params.get("topic")
            or body_json.get("type")
            or body_json.get("topic")
            or "payment"
        )
        if str(notif_type).lower() != "payment":
            return {"received": True, "processed": False, "reason": "ignored_topic"}

        if payment_id_raw is None or str(payment_id_raw).strip() == "":
            return {"received": True, "processed": False, "reason": "missing_payment_id"}

        payment_id = str(payment_id_raw).strip()
        # SEC-04: el id viaja en la URL de la API de MP con nuestro token; solo dígitos (evita "../").
        if not MP_PAYMENT_ID_RE.match(payment_id):
            return {"received": True, "processed": False, "reason": "invalid_payment_id"}
        try:
            payment = mp.get_payment(payment_id, s.mp_access_token)
        except MercadoPagoAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        # Aviso falso de un pago inexistente -> NO acredita
        if payment is None:
            return {"received": True, "processed": False, "reason": "payment_not_found_in_mp"}

        external_reference = str(payment.get("external_reference") or "").strip()
        if not external_reference:
            return {"received": True, "processed": False, "reason": "missing_external_reference"}

        conn = get_connection(s.database_path)
        try:
            compra = conn.execute(
                "SELECT id FROM compras WHERE id = ?", (external_reference,)
            ).fetchone()
            if not compra:
                return {"received": True, "processed": False, "reason": "unknown_compra"}

            outcome = _reconcile_compra_with_mp_payment(conn, external_reference, payment, s)
            return {"received": True, "processed": True, "outcome": outcome}
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # ARCHIVOS ESTÁTICOS E INTERFAZ WEB ESTILO STAKE.COM
    # ------------------------------------------------------------------------

    if FRONTEND_DIR.exists():
        application.mount(
            "/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static"
        )

        @application.get("/")
        def serve_spa_index():
            return FileResponse(str(FRONTEND_DIR / "index.html"))

    return application


app = create_app()
