"""Pruebas de ataque: simulan lo que intentaría el profesor (ver SECURITY.md)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.mp_client import SimulatedMercadoPagoClient

SECRET = "clave-pruebas-unitarias-segura"


def _env(tmp_path: Path, bienvenida: str = "1000") -> tuple[TestClient, Path]:
    db = tmp_path / "sec.db"
    settings = Settings.from_env(
        {
            "APP_SECRET_KEY": SECRET,
            "DATABASE_PATH": str(db),
            "FICHAS_BIENVENIDA": bienvenida,
            "MP_ACCESS_TOKEN": "TEST-X",
        }
    )
    return TestClient(create_app(settings=settings, mp_client=SimulatedMercadoPagoClient())), db


def _reg(client: TestClient, user: str = "alumno_a", pw: str = "secreto123") -> dict[str, str]:
    r = client.post("/api/auth/register", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _saldo(client: TestClient, h: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=h).json()["user"]["fichas"]


def _forge(uid: int, secret: str, sv: int = 0) -> str:
    raw = json.dumps({"uid": uid, "sv": sv, "exp": int(time.time()) + 3600, "jti": "x"}).encode()
    b64 = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return b64 + "." + hmac.new(secret.encode(), b64.encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- Saldo / dinero


def test_no_se_puede_inyectar_saldo_ni_apuestas_invalidas(tmp_path: Path):
    client, _ = _env(tmp_path)
    h = _reg(client)
    ataques = [
        ("/api/games/slots/spin", {"bet": -1000}),
        ("/api/games/slots/spin", {"bet": 0}),
        ("/api/games/slots/spin", {"bet": 10.5}),
        ("/api/games/slots/spin", {"bet": 10, "fichas": 999999}),
        ("/api/games/slots/spin", {"bet": 50000}),  # más que el saldo
        ("/api/games/blackjack/start", {"bet": 10, "payout": 999999}),
        ("/api/games/sports/bet", {"apuesta": 10, "selecciones": [{"event_id": "nba_lal_bos", "market_key": "home", "odds": 999}]}),
        ("/api/games/sports/bet", {"apuesta": 10, "selecciones": [{"event_id": "nba_lal_bos", "market_key": "inventado"}]}),
        ("/api/pagos/crear", {"pesos": 1, "acepta_terminos": True}),
    ]
    for path, body in ataques:
        assert client.post(path, json=body, headers=h).status_code in (400, 404, 422), (path, body)
    assert _saldo(client, h) == 1000
    assert client.post("/api/retirar", headers=h).status_code in (404, 405)


def test_bono_concurrente_solo_se_entrega_una_vez(tmp_path: Path):
    client, db = _env(tmp_path, bienvenida="0")
    h = _reg(client)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: client.post("/api/auth/bono-gratis", headers=h).status_code, range(8)))
    assert codes.count(200) == 1
    assert _saldo(client, h) == 250

    # Aunque vuelva a quedar sin fichas, no hay otro bono hasta 24 h después.
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE users SET fichas = 0")
    assert client.post("/api/auth/bono-gratis", headers=h).status_code == 429


def test_apuestas_concurrentes_no_dejan_saldo_negativo(tmp_path: Path):
    client, _ = _env(tmp_path, bienvenida="100")
    h = _reg(client)
    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda _: client.post("/api/games/slots/spin", json={"bet": 100}, headers=h), range(10)))
    assert _saldo(client, h) >= 0


def test_webhook_rechaza_ids_con_ruta(tmp_path: Path):
    client, _ = _env(tmp_path)
    r = client.post("/api/pagos/webhook?type=payment&data.id=../../users/me")
    assert r.json()["reason"] == "invalid_payment_id"


# ---------------------------------------------------------------- Otras cuentas


def test_token_falsificado_o_alterado_no_da_acceso(tmp_path: Path):
    client, _ = _env(tmp_path)
    _reg(client, "victima")
    h = _reg(client, "atacante")
    token = h["Authorization"].split()[1]
    b64, sig = token.split(".")
    datos = json.loads(base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
    datos["uid"] = 1
    b64_mod = base64.urlsafe_b64encode(json.dumps(datos).encode()).decode().rstrip("=")
    for t in (f"{b64_mod}.{sig}", _forge(1, "cambia-esta-clave-secreta-escolar-2026"), "basura", ""):
        r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t}"})
        assert r.json()["authenticated"] is False


def test_clave_por_defecto_de_env_example_se_ignora():
    s = Settings.from_env({"APP_SECRET_KEY": "cambia-esta-clave-secreta-escolar-2026"})
    assert s.app_secret_key != "cambia-esta-clave-secreta-escolar-2026"


def test_no_se_accede_a_recursos_de_otro_usuario(tmp_path: Path):
    client, _ = _env(tmp_path)
    hv = _reg(client, "victima")
    ha = _reg(client, "atacante")
    mano = client.post("/api/games/blackjack/start", json={"bet": 10}, headers=hv).json()["hand"]
    boleto = client.post(
        "/api/games/sports/bet",
        json={"apuesta": 10, "selecciones": [{"event_id": "nba_lal_bos", "market_key": "home"}]},
        headers=hv,
    ).json()["bet"]["id"]
    if mano["status"] == "playing":
        r = client.post("/api/games/blackjack/action", json={"hand_id": mano["hand_id"], "action": "stand"}, headers=ha)
        assert r.status_code == 404
    assert client.post(f"/api/games/sports/simulate/{boleto}", headers=ha).status_code == 404
    personal = client.get("/api/ledger", headers=ha).json()["personal"]
    assert all(m["tipo"] == "bienvenida" for m in personal) and len(personal) == 1


def test_logout_revoca_el_token_en_servidor(tmp_path: Path):
    client, _ = _env(tmp_path)
    h = _reg(client)
    assert client.get("/api/auth/me", headers=h).json()["authenticated"] is True
    client.post("/api/auth/logout", headers=h)
    assert client.get("/api/auth/me", headers=h).json()["authenticated"] is False
    assert client.post("/api/games/slots/spin", json={"bet": 10}, headers=h).status_code == 401


def test_fuerza_bruta_bloquea_login(tmp_path: Path):
    client, _ = _env(tmp_path)
    _reg(client, "victima", "correcta123")
    for _ in range(5):
        r = client.post("/api/auth/login", json={"username": "victima", "password": "mala1234"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"username": "victima", "password": "correcta123"})
    assert r.status_code == 429


def test_registro_valida_contrasena(tmp_path: Path):
    client, _ = _env(tmp_path)
    assert client.post("/api/auth/register", json={"username": "corto", "password": "1234567"}).status_code == 400
    largo = client.post("/api/auth/register", json={"username": "largo", "password": "ñ" * 40})
    assert largo.status_code == 422  # antes: 500 por límite de bcrypt
    inyeccion = client.post("/api/auth/register", json={"username": "x' OR '1'='1", "password": "secreto123"})
    assert inyeccion.status_code == 400


def test_cabeceras_de_seguridad_y_sin_docs(tmp_path: Path):
    client, _ = _env(tmp_path)
    r = client.get("/api/auth/me")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"
    for p in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(p).status_code == 404


def test_cf_connecting_ip_solo_se_respeta_si_se_activa(tmp_path: Path):
    """Sin la bandera, falsificar CF-Connecting-IP no evade el límite de registros por IP."""
    client, _ = _env(tmp_path)
    codigos = [
        client.post(
            "/api/auth/register",
            json={"username": f"spoof_{i}", "password": "secreto123"},
            headers={"CF-Connecting-IP": f"10.0.0.{i}"},
        ).status_code
        for i in range(6)
    ]
    assert codigos[-1] == 429

    # En Render (bandera activa) cada visitante tiene su propio límite, no el del proxy.
    settings = Settings.from_env(
        {"APP_SECRET_KEY": SECRET, "DATABASE_PATH": str(tmp_path / "cf.db"), "CONFIAR_CF_CONNECTING_IP": "1"}
    )
    cf = TestClient(create_app(settings=settings, mp_client=SimulatedMercadoPagoClient()))
    for i in range(6):
        r = cf.post(
            "/api/auth/register",
            json={"username": f"real_{i}", "password": "secreto123"},
            headers={"CF-Connecting-IP": f"10.0.1.{i}"},
        )
        assert r.status_code == 200, r.text


# ---------------------------------------------------------------- Retiro (devolución de compra)


def _env_mp(tmp_path: Path, bienvenida: str = "0"):
    sim = SimulatedMercadoPagoClient()
    settings = Settings.from_env(
        {"APP_SECRET_KEY": SECRET, "DATABASE_PATH": str(tmp_path / "ret.db"),
         "FICHAS_BIENVENIDA": bienvenida, "MP_ACCESS_TOKEN": "TEST-X"}
    )
    return TestClient(create_app(settings=settings, mp_client=sim)), sim


def _compra_pagada(client: TestClient, sim, h, pesos: int = 50) -> str:
    cid = client.post("/api/pagos/crear", json={"pesos": pesos, "acepta_terminos": True}, headers=h).json()["compra"]["id"]
    sim.simulate_payment(external_reference=cid, transaction_amount=float(pesos))
    assert client.post(f"/api/pagos/verificar/{cid}", headers=h).json()["compra"]["estado"] == "acreditada"
    return cid


def test_retiro_solo_devuelve_lo_comprado_una_vez(tmp_path: Path):
    client, sim = _env_mp(tmp_path)
    h = _reg(client)
    cid = _compra_pagada(client, sim, h)
    comprado = _saldo(client, h)
    # Simula que ganó mucho: aun así solo puede retirar la compra, no las ganancias.
    with sqlite3.connect(tmp_path / "ret.db") as c:
        c.execute("UPDATE users SET fichas = fichas * 10")
    r = client.post(f"/api/pagos/retirar/{cid}", headers=h)
    assert r.status_code == 200 and r.json()["pesos"] == 50
    assert _saldo(client, h) == comprado * 9
    assert client.post(f"/api/pagos/retirar/{cid}", headers=h).status_code == 400  # doble retiro
    pid = next(iter(sim.payments))
    assert sim.payments[pid]["status"] == "refunded"
    # El aviso de MP de la devolución no descuenta otra vez.
    client.post(f"/api/pagos/webhook?data.id={pid}&type=payment")
    assert _saldo(client, h) == comprado * 9


def test_retiro_requiere_fichas_y_compra_propia(tmp_path: Path):
    client, sim = _env_mp(tmp_path)
    h = _reg(client)
    cid = _compra_pagada(client, sim, h)
    intruso = _reg(client, "intruso")
    assert client.post(f"/api/pagos/retirar/{cid}", headers=intruso).status_code == 404
    assert client.post("/api/pagos/retirar/cmp_inventada", headers=h).status_code == 404
    r = client.post(f"/api/pagos/retirar/{cid}", json={"pesos": 9999}, headers=h)  # el monto del cliente se ignora
    assert r.status_code == 200 and r.json()["pesos"] == 50


def test_retiro_sin_fichas_suficientes_se_rechaza(tmp_path: Path):
    client, sim = _env_mp(tmp_path)
    h = _reg(client)
    cid = _compra_pagada(client, sim, h)
    with sqlite3.connect(tmp_path / "ret.db") as c:
        c.execute("UPDATE users SET fichas = 10")  # las perdió jugando
    assert client.post(f"/api/pagos/retirar/{cid}", headers=h).status_code == 400
    assert _saldo(client, h) == 10


def test_retiro_concurrente_solo_una_devolucion(tmp_path: Path):
    client, sim = _env_mp(tmp_path)
    h = _reg(client)
    cid = _compra_pagada(client, sim, h)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: client.post(f"/api/pagos/retirar/{cid}", headers=h).status_code, range(8)))
    assert codes.count(200) == 1
    assert _saldo(client, h) == 0


def test_retiro_fallido_en_mp_regresa_las_fichas(tmp_path: Path):
    client, sim = _env_mp(tmp_path)
    h = _reg(client)
    cid = _compra_pagada(client, sim, h)
    antes = _saldo(client, h)
    sim.fail_refunds = True
    assert client.post(f"/api/pagos/retirar/{cid}", headers=h).status_code == 502
    assert _saldo(client, h) == antes
    sim.fail_refunds = False
    assert client.post(f"/api/pagos/retirar/{cid}", headers=h).status_code == 200
