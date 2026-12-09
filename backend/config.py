"""Configuración centralizada por variables de entorno (nunca secretos en código)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from typing import Mapping, Optional

from dotenv import load_dotenv

load_dotenv()

_FALLBACK_RUNTIME_SECRET = secrets.token_hex(32)
_INSECURE_SECRETS = {"cambia-esta-clave-secreta-escolar-2026", "changeme", "secret"}


def _parse_int(value: Optional[str], default: int, minimum: int = 1) -> int:
    if value is None or not str(value).strip():
        return default
    try:
        parsed = int(str(value).strip())
        return max(minimum, parsed)
    except ValueError:
        return default


def _parse_packages(raw: Optional[str]) -> list[int]:
    if not raw or not raw.strip():
        return [50, 100, 200]
    packages: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            val = int(part)
            if val > 0 and val not in packages:
                packages.append(val)
        except ValueError:
            continue
    return sorted(packages) if packages else [50, 100, 200]


@dataclass(frozen=True)
class Settings:
    app_secret_key: str
    database_path: str
    fichas_bienvenida: int
    mp_access_token: str
    mp_modo: str  # "prueba" o "real"
    mp_webhook_secret: str
    public_base_url: str
    mp_api_base_url: str
    mp_fichas_por_peso: int
    mp_paquetes_mxn: list[int]
    mp_max_diario_mxn: int
    mp_max_intentos_hora: int
    # Solo detrás de Cloudflare (Render): ahí CF-Connecting-IP lo pone el proxy, no el cliente.
    confiar_cf_connecting_ip: bool = False

    @property
    def compras_habilitadas(self) -> bool:
        return bool(self.mp_access_token.strip())

    @property
    def es_https(self) -> bool:
        return self.public_base_url.lower().startswith("https://")

    @property
    def es_modo_prueba(self) -> bool:
        return self.mp_modo != "real"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        source = env if env is not None else os.environ
        secret = (source.get("APP_SECRET_KEY") or "").strip()
        # SEC-01: la clave pública de .env.example (o una muy corta) permitiría falsificar sesiones.
        if secret in _INSECURE_SECRETS or len(secret) < 16:
            if secret:
                print("[SEGURIDAD] APP_SECRET_KEY insegura ignorada; se usa una clave aleatoria temporal.")
            secret = _FALLBACK_RUNTIME_SECRET
        db_path = (source.get("DATABASE_PATH") or "casino_royal_stake.db").strip()
        bienvenida = _parse_int(source.get("FICHAS_BIENVENIDA"), default=1000, minimum=0)

        mp_token = (source.get("MP_ACCESS_TOKEN") or "").strip()
        modo_raw = (source.get("MP_MODO") or "prueba").strip().lower()
        mp_modo = "real" if modo_raw == "real" else "prueba"
        mp_webhook_secret = (source.get("MP_WEBHOOK_SECRET") or "").strip()

        base_url = (source.get("PUBLIC_BASE_URL") or "http://localhost:8000").strip().rstrip("/")
        api_base = (source.get("MP_API_BASE_URL") or "https://api.mercadopago.com").strip().rstrip("/")

        fichas_por_peso = _parse_int(source.get("MP_FICHAS_POR_PESO"), default=20, minimum=1)
        paquetes = _parse_packages(source.get("MP_PAQUETES_MXN"))
        max_diario = _parse_int(source.get("MP_MAX_DIARIO_MXN"), default=500, minimum=1)
        max_intentos_hora = _parse_int(source.get("MP_MAX_INTENTOS_HORA"), default=10, minimum=1)

        return cls(
            app_secret_key=secret,
            database_path=db_path,
            fichas_bienvenida=bienvenida,
            mp_access_token=mp_token,
            mp_modo=mp_modo,
            mp_webhook_secret=mp_webhook_secret,
            public_base_url=base_url,
            mp_api_base_url=api_base,
            mp_fichas_por_peso=fichas_por_peso,
            mp_paquetes_mxn=paquetes,
            mp_max_diario_mxn=max_diario,
            mp_max_intentos_hora=max_intentos_hora,
            confiar_cf_connecting_ip=(source.get("CONFIAR_CF_CONNECTING_IP") or "").strip() == "1",
        )
