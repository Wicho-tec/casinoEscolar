"""Pruebas automáticas integrales con Mercado Pago SIMULADO (100% sin internet).

Verifica todos los requisitos funcionales y de seguridad:
1. Sin MP_ACCESS_TOKEN la compra está desactivada.
2. Pago aprobado (MXN + monto exacto + external_reference) acredita UNA sola vez.
3. Avisos repetidos (webhook + botón Revisar) son idempotentes y NO duplican fichas.
4. Monto o moneda distintos (o external_reference distinto) NO acreditan.
5. Pago rechazado NO acredita.
6. Contracargo (charged_back) y devolución (refunded) retiran las fichas una sola vez.
7. Aviso falso de un pago inexistente en Mercado Pago NO acredita.
8. Un usuario NO puede ver ni verificar la compra de otro usuario (403).
9. Se respeta el máximo diario en MXN y el límite de intentos por hora (429).
10. Firma x-signature HMAC-SHA256 inválida o ausente se rechaza (401) y firma válida acredita.
11. Reglas de Checkout Pro: sandbox_init_point en modo prueba; notification_url + auto_return solo en HTTPS.
12. Seguridad del saldo en juegos (Blackjack, Tragaperras, Deportes) y ausencia total de retiros.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.mp_client import SimulatedMercadoPagoClient
from backend.security import build_mp_webhook_signature


def _make_test_env(
    tmp_path: Path,
    *,
    mp_token: str = "TEST-SECRET-TOKEN-MX",
    mp_modo: str = "prueba",
    webhook_secret: str = "",
    public_url: str = "http://localhost:8000",
    max_diario: str = "500",
    max_intentos_hora: str = "10",
    fichas_por_peso: str = "20",
    paquetes: str = "50,100,200",
) -> tuple[TestClient, SimulatedMercadoPagoClient]:
    db_file = tmp_path / "test_casino.db"
    settings = Settings.from_env(
        {
            "APP_SECRET_KEY": "clave-pruebas-unitarias-segura",
            "DATABASE_PATH": str(db_file),
            "FICHAS_BIENVENIDA": "1000",
            "MP_ACCESS_TOKEN": mp_token,
            "MP_MODO": mp_modo,
            "MP_WEBHOOK_SECRET": webhook_secret,
            "PUBLIC_BASE_URL": public_url,
            "MP_FICHAS_POR_PESO": fichas_por_peso,
            "MP_PAQUETES_MXN": paquetes,
            "MP_MAX_DIARIO_MXN": max_diario,
            "MP_MAX_INTENTOS_HORA": max_intentos_hora,
        }
    )
    sim_mp = SimulatedMercadoPagoClient()
    app = create_app(settings=settings, mp_client=sim_mp)
    return TestClient(app), sim_mp


def _register_and_headers(
    client: TestClient, username: str = "alumno_uno", password: str = "secreto123"
) -> dict[str, str]:
    resp = client.post("/api/auth/register", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_01_sin_token_la_compra_esta_desactivada(tmp_path: Path):
    client, _ = _make_test_env(tmp_path, mp_token="")
    headers = _register_and_headers(client)

    cfg = client.get("/api/pagos/config", headers=headers).json()
    assert cfg["compras_habilitadas"] is False

    resp = client.post(
        "/api/pagos/crear",
        json={"pesos": 100, "acepta_terminos": True},
        headers=headers,
    )
    assert resp.status_code == 503


def test_02_pago_aprobado_acredita_una_vez_y_avisos_repetidos_no_duplican(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    # Saldo inicial de bienvenida = 1000 fichas
    assert client.get("/api/auth/me", headers=headers).json()["user"]["fichas"] == 1000

    # Crear compra de $100 MXN -> 2000 fichas
    crear = client.post(
        "/api/pagos/crear",
        json={"pesos": 100, "acepta_terminos": True},
        headers=headers,
    )
    assert crear.status_code == 200
    compra_id = crear.json()["compra"]["id"]
    assert crear.json()["compra"]["estado"] == "pendiente"
    assert crear.json()["compra"]["fichas"] == 2000

    # Simular pago aprobado en Mercado Pago
    payment = sim_mp.simulate_payment(
        external_reference=compra_id,
        transaction_amount=100.0,
        status="approved",
        currency_id="MXN",
        payment_id="88001",
    )

    # 1er webhook acredita las 2000 fichas -> saldo pasa a 3000
    w1 = client.post(
        f"/api/pagos/webhook?data.id={payment['id']}&type=payment",
        json={"type": "payment", "data": {"id": str(payment["id"])}},
    )
    assert w1.status_code == 200
    assert client.get("/api/auth/me", headers=headers).json()["user"]["fichas"] == 3000

    # Avisos repetidos por webhook y recargas de botón "Revisar" NO duplican fichas
    for _ in range(3):
        w_dup = client.post(
            f"/api/pagos/webhook?data.id={payment['id']}&type=payment",
            json={"type": "payment", "data": {"id": str(payment["id"])}},
        )
        assert w_dup.status_code == 200

        ver_dup = client.post(f"/api/pagos/verificar/{compra_id}", headers=headers)
        assert ver_dup.status_code == 200
        assert ver_dup.json()["compra"]["estado"] == "acreditada"
        assert ver_dup.json()["fichas"] == 3000

    assert client.get("/api/auth/me", headers=headers).json()["user"]["fichas"] == 3000


def test_03_monto_o_moneda_distintos_no_acreditan(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    # Caso A: Monto distinto ($50 pagados para paquete de $100)
    c1 = client.post(
        "/api/pagos/crear", json={"pesos": 100, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]
    sim_mp.simulate_payment(
        external_reference=c1,
        transaction_amount=50.0,
        status="approved",
        currency_id="MXN",
        payment_id="88002",
    )
    r1 = client.post(f"/api/pagos/verificar/{c1}", headers=headers)
    assert r1.status_code == 200
    assert r1.json()["compra"]["estado"] == "rechazada"
    assert r1.json()["fichas"] == 1000

    # Caso B: Moneda distinta (USD en lugar de MXN)
    c2 = client.post(
        "/api/pagos/crear", json={"pesos": 100, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]
    sim_mp.simulate_payment(
        external_reference=c2,
        transaction_amount=100.0,
        status="approved",
        currency_id="USD",
        payment_id="88003",
    )
    r2 = client.post(f"/api/pagos/verificar/{c2}", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["compra"]["estado"] == "rechazada"
    assert r2.json()["fichas"] == 1000

    # Caso C: external_reference distinto NO acredita
    c3 = client.post(
        "/api/pagos/crear", json={"pesos": 100, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]
    sim_mp.simulate_payment(
        external_reference="cmp_otra_compra_ajena",
        transaction_amount=100.0,
        status="approved",
        currency_id="MXN",
        payment_id="88099",
    )
    client.post(
        "/api/pagos/webhook?data.id=88099&type=payment",
        json={"type": "payment", "data": {"id": "88099"}},
    )
    r3 = client.post(f"/api/pagos/verificar/{c3}", headers=headers)
    assert r3.json()["compra"]["estado"] == "pendiente"
    assert r3.json()["fichas"] == 1000


def test_13_casilla_obligatoria_y_reembolso_refunded(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    # Sin marcar casilla obligatoria (+18 / sin retiros) se rechaza con 400
    no_consent = client.post(
        "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": False}, headers=headers
    )
    assert no_consent.status_code == 400

    # Devolución "refunded" también retira las fichas acreditadas
    cid = client.post(
        "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]
    sim_mp.simulate_payment(cid, 50.0, status="approved", currency_id="MXN", payment_id="99111")
    assert client.post(f"/api/pagos/verificar/{cid}", headers=headers).json()["fichas"] == 2000

    sim_mp.update_payment_status("99111", "refunded")
    ver_ref = client.post(f"/api/pagos/verificar/{cid}", headers=headers).json()
    assert ver_ref["compra"]["estado"] == "devuelta"
    assert ver_ref["fichas"] == 1000


def test_04_pago_rechazado_no_acredita(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    compra_id = client.post(
        "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]

    sim_mp.simulate_payment(
        external_reference=compra_id,
        transaction_amount=50.0,
        status="rejected",
        currency_id="MXN",
        payment_id="88004",
    )

    ver = client.post(f"/api/pagos/verificar/{compra_id}", headers=headers)
    assert ver.status_code == 200
    assert ver.json()["compra"]["estado"] == "rechazada"
    assert ver.json()["fichas"] == 1000


def test_05_contracargo_y_devolucion_retiran_las_fichas(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    # Compra de $200 MXN -> +4000 fichas (saldo: 1000 -> 5000)
    compra_id = client.post(
        "/api/pagos/crear", json={"pesos": 200, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]

    sim_mp.simulate_payment(
        external_reference=compra_id,
        transaction_amount=200.0,
        status="approved",
        currency_id="MXN",
        payment_id="88005",
    )
    ver_ok = client.post(f"/api/pagos/verificar/{compra_id}", headers=headers)
    assert ver_ok.json()["fichas"] == 5000
    assert ver_ok.json()["compra"]["estado"] == "acreditada"

    # Ahora ocurre un contracargo (charged_back) en Mercado Pago
    sim_mp.update_payment_status("88005", "charged_back")
    wh = client.post(
        "/api/pagos/webhook?data.id=88005&type=payment",
        json={"type": "payment", "data": {"id": "88005"}},
    )
    assert wh.status_code == 200

    # Las 4000 fichas fueron retiradas -> saldo regresa a 1000 y estado = devuelta
    me_after = client.get("/api/auth/me", headers=headers).json()["user"]
    assert me_after["fichas"] == 1000

    # Si llega otro aviso repetido de charged_back, NO vuelve a descontar
    client.post(
        "/api/pagos/webhook?data.id=88005&type=payment",
        json={"type": "payment", "data": {"id": "88005"}},
    )
    ver_after = client.post(f"/api/pagos/verificar/{compra_id}", headers=headers)
    assert ver_after.json()["compra"]["estado"] == "devuelta"
    assert ver_after.json()["fichas"] == 1000


def test_06_aviso_falso_de_pago_inexistente_no_acredita(tmp_path: Path):
    client, _ = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    compra_id = client.post(
        "/api/pagos/crear", json={"pesos": 200, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]

    # Atacante envía un webhook falso inventando un pago aprobado en el body
    fake_wh = client.post(
        "/api/pagos/webhook?data.id=99999999&type=payment",
        json={
            "type": "payment",
            "status": "approved",
            "transaction_amount": 200,
            "external_reference": compra_id,
            "data": {"id": "99999999"},
        },
    )
    assert fake_wh.status_code == 200
    assert fake_wh.json()["processed"] is False

    # La compra sigue pendiente y el saldo intacto en 1000
    mis = client.get("/api/pagos/mis-compras", headers=headers).json()["compras"]
    assert mis[0]["estado"] == "pendiente"
    assert client.get("/api/auth/me", headers=headers).json()["user"]["fichas"] == 1000


def test_07_no_se_puede_verificar_ni_ver_la_compra_de_otro_usuario(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path)
    headers_alice = _register_and_headers(client, username="alice_mx")
    headers_bob = _register_and_headers(client, username="bob_mx")

    compra_alice = client.post(
        "/api/pagos/crear", json={"pesos": 100, "acepta_terminos": True}, headers=headers_alice
    ).json()["compra"]["id"]

    sim_mp.simulate_payment(
        external_reference=compra_alice,
        transaction_amount=100.0,
        status="approved",
        currency_id="MXN",
        payment_id="88007",
    )

    # Bob intenta verificar la compra de Alice -> 403 Forbidden
    intruso = client.post(f"/api/pagos/verificar/{compra_alice}", headers=headers_bob)
    assert intruso.status_code == 403

    # Bob tampoco ve la compra de Alice en su listado
    compras_bob = client.get("/api/pagos/mis-compras", headers=headers_bob).json()["compras"]
    assert compras_bob == []
    assert client.get("/api/auth/me", headers=headers_bob).json()["user"]["fichas"] == 1000


def test_08_se_respeta_el_maximo_diario_y_limite_por_hora(tmp_path: Path):
    client, sim_mp = _make_test_env(tmp_path, max_diario="500", max_intentos_hora="4")
    headers = _register_and_headers(client)

    # Compra 1 de $200 MXN (acumulado hoy: $200)
    c1 = client.post(
        "/api/pagos/crear", json={"pesos": 200, "acepta_terminos": True}, headers=headers
    )
    assert c1.status_code == 200
    id1 = c1.json()["compra"]["id"]
    sim_mp.simulate_payment(id1, 200.0, status="approved", currency_id="MXN", payment_id="9101")
    client.post(f"/api/pagos/verificar/{id1}", headers=headers)

    # Compra 2 de $200 MXN (acumulado hoy: $400)
    c2 = client.post(
        "/api/pagos/crear", json={"pesos": 200, "acepta_terminos": True}, headers=headers
    )
    assert c2.status_code == 200
    id2 = c2.json()["compra"]["id"]
    sim_mp.simulate_payment(id2, 200.0, status="approved", currency_id="MXN", payment_id="9102")
    client.post(f"/api/pagos/verificar/{id2}", headers=headers)

    # Intento de otra compra de $200 MXN ($400 + $200 = $600 > $500) -> Rechazada 400
    exceso = client.post(
        "/api/pagos/crear", json={"pesos": 200, "acepta_terminos": True}, headers=headers
    )
    assert exceso.status_code == 400

    # Compra de $100 MXN ($400 + $100 = $500 exactos) -> Permitida (3er intento en la hora)
    c3 = client.post(
        "/api/pagos/crear", json={"pesos": 100, "acepta_terminos": True}, headers=headers
    )
    assert c3.status_code == 200


def test_09_limite_intentos_por_hora(tmp_path: Path):
    client, _ = _make_test_env(tmp_path, max_diario="5000", max_intentos_hora="2")
    headers = _register_and_headers(client)

    assert (
        client.post(
            "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=headers
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=headers
        ).status_code
        == 200
    )
    # 3er intento en la misma hora -> 429 Too Many Requests
    bloqueado = client.post(
        "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=headers
    )
    assert bloqueado.status_code == 429


def test_10_firma_webhook_invalida_se_rechaza_y_valida_acredita(tmp_path: Path):
    secret = "mi_secreto_webhook_mp_2026"
    client, sim_mp = _make_test_env(tmp_path, webhook_secret=secret)
    headers = _register_and_headers(client)

    compra_id = client.post(
        "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=headers
    ).json()["compra"]["id"]

    sim_mp.simulate_payment(
        external_reference=compra_id,
        transaction_amount=50.0,
        status="approved",
        currency_id="MXN",
        payment_id="77001",
    )

    # 1. Sin encabezado x-signature -> 401
    r_missing = client.post(
        "/api/pagos/webhook?data.id=77001&type=payment",
        json={"type": "payment", "data": {"id": "77001"}},
    )
    assert r_missing.status_code == 401

    # 2. Firma x-signature falsificada -> 401 y saldo no cambia
    r_bad = client.post(
        "/api/pagos/webhook?data.id=77001&type=payment",
        headers={
            "x-request-id": "req-abc-123",
            "x-signature": "ts=1700000000,v1=deadbeef0000invalid",
        },
        json={"type": "payment", "data": {"id": "77001"}},
    )
    assert r_bad.status_code == 401
    assert client.get("/api/auth/me", headers=headers).json()["user"]["fichas"] == 1000

    # 3. Firma HMAC-SHA256 auténtica sobre "id:{data.id};request-id:{x-request-id};ts:{ts};" -> 200 y acredita +1000 fichas
    valid_sig = build_mp_webhook_signature(
        data_id="77001",
        x_request_id="req-abc-123",
        ts="1700000000",
        webhook_secret=secret,
    )
    r_ok = client.post(
        "/api/pagos/webhook?data.id=77001&type=payment",
        headers={
            "x-request-id": "req-abc-123",
            "x-signature": valid_sig,
        },
        json={"type": "payment", "data": {"id": "77001"}},
    )
    assert r_ok.status_code == 200
    assert client.get("/api/auth/me", headers=headers).json()["user"]["fichas"] == 2000


def test_11_checkout_pro_reglas_http_vs_https_y_sandbox(tmp_path: Path):
    # En HTTP local + modo prueba: usa sandbox_init_point y NO envía auto_return ni notification_url
    client_http, sim_http = _make_test_env(
        tmp_path / "http", mp_modo="prueba", public_url="http://localhost:8000"
    )
    h1 = _register_and_headers(client_http)
    res_http = client_http.post(
        "/api/pagos/crear", json={"pesos": 50, "acepta_terminos": True}, headers=h1
    ).json()
    assert "sandbox.mercadopago.com.mx" in res_http["checkout_url"]
    assert "auto_return" not in sim_http.last_preference_payload
    assert "notification_url" not in sim_http.last_preference_payload

    # En HTTPS público + modo real: usa init_point y SÍ envía auto_return + notification_url
    client_https, sim_https = _make_test_env(
        tmp_path / "https", mp_modo="real", public_url="https://casino-escolar.ejemplo.mx"
    )
    h2 = _register_and_headers(client_https)
    res_https = client_https.post(
        "/api/pagos/crear", json={"pesos": 100, "acepta_terminos": True}, headers=h2
    ).json()
    assert "www.mercadopago.com.mx" in res_https["checkout_url"]
    assert sim_https.last_preference_payload["auto_return"] == "approved"
    assert (
        sim_https.last_preference_payload["notification_url"]
        == "https://casino-escolar.ejemplo.mx/api/pagos/webhook"
    )


def test_12_seguridad_juegos_saldo_en_servidor_y_cero_retiros(tmp_path: Path):
    client, _ = _make_test_env(tmp_path)
    headers = _register_and_headers(client)

    # No existe endpoint de retiro/cobro en dinero
    assert client.post("/api/pagos/retirar", headers=headers).status_code in (404, 405)

    # El navegador NO puede inyectar saldo ni campos tramposos en juegos o pagos
    tamper = client.post(
        "/api/games/slots/spin",
        json={"bet": 50, "fichas": 999999},
        headers=headers,
    )
    assert tamper.status_code == 422

    # Flujo real Blackjack en servidor (carta oculta del crupier protegida)
    bj = client.post("/api/games/blackjack/start", json={"bet": 100}, headers=headers)
    assert bj.status_code == 200
    hand = bj.json()["hand"]
    if hand["status"] == "playing":
        assert hand["dealer_cards"][1]["rank"] == "?"
        stand = client.post(
            "/api/games/blackjack/action",
            json={"hand_id": hand["hand_id"], "action": "stand"},
            headers=headers,
        )
        assert stand.status_code == 200
        assert stand.json()["hand"]["status"] != "playing"

    # Flujo real Tragaperras 5x3 en servidor
    spin = client.post("/api/games/slots/spin", json={"bet": 45}, headers=headers)
    assert spin.status_code == 200
    assert len(spin.json()["spin"]["reels"]) == 5

    # Flujo real Apuestas Deportivas Parlay + Simulador en servidor
    bet = client.post(
        "/api/games/sports/bet",
        json={
            "apuesta": 50,
            "selecciones": [
                {"event_id": "ligamx_ame_caz", "market_key": "home"},
                {"event_id": "nba_lal_bos", "market_key": "away"},
            ],
        },
        headers=headers,
    )
    assert bet.status_code == 200
    bet_id = bet.json()["bet"]["id"]
    assert bet.json()["bet"]["tipo"] == "parlay"

    sim = client.post(f"/api/games/sports/simulate/{bet_id}", headers=headers)
    assert sim.status_code == 200
    assert sim.json()["estado"] in ("ganada", "perdida")
