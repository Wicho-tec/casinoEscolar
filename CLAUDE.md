# Royal Stake MX — Casino escolar (Cómputo en la Nube)

Proyecto escolar. **La evaluación es sobre seguridad**: el profesor intentará subirse el saldo, entrar a otras
cuentas y otros ataques. Cualquier cambio debe mantener las reglas de abajo y pasar `tests/`.

## Stack
- Backend: Python 3.12 + FastAPI + SQLite (WAL). Entrada: `run.py` (puerto 8000) → `backend.main:app`.
- Frontend: HTML/CSS/JS sin build en `frontend/`, servido en `/static` y `/`.
- Pagos: Mercado Pago Checkout Pro (solo compra de fichas; sin retiros).
- Entorno virtual: `venv/` → usar `venv\Scripts\python.exe` (el Python global no tiene bcrypt).

## Comandos
```powershell
venv\Scripts\python.exe run.py            # servidor en http://localhost:8000
venv\Scripts\python.exe -m pytest -q      # 30 pruebas (funcionales + ataques)
```

## Mapa
- `backend/main.py` — `create_app()`: todos los endpoints, auth, limitadores (`_Throttle`), cabeceras de seguridad, conciliación con MP.
- `backend/games_engine.py` — Blackjack, tragaperras y simulador deportivo (RNG `secrets.SystemRandom`).
- `backend/security.py` — bcrypt, tokens de sesión HMAC (`uid`, `sv`, `exp`), firma webhook MP.
- `backend/database.py` — esquema + migraciones ligeras en `init_db`; `atomic_transaction` = `BEGIN IMMEDIATE`.
- `backend/config.py` — `Settings.from_env`; descarta `APP_SECRET_KEY` débil/por defecto.
- `backend/mp_client.py` — cliente HTTP de MP y `SimulatedMercadoPagoClient` para pruebas.
- `tests/test_casino_and_mp.py` (flujos y MP), `tests/test_seguridad.py` (ataques).
- `SECURITY.md` — auditoría: fallos encontrados, arreglos y ataques probados.

## Reglas de seguridad que no se deben romper
1. **El saldo solo cambia en el servidor**, dentro de `atomic_transaction`, y cada cambio deja registro en `movimientos_fichas` (`_record_ledger`).
2. **Nunca aceptar del cliente** saldo, premio, momio, cartas ni resultados. Todo payload hereda de `StrictModel` (`extra="forbid"`) con límites (`ge`, `le`).
3. **Todo recurso se filtra por `user["id"]`** del token (manos, boletos, compras, historial). Recurso ajeno → 404/403.
4. SQL siempre parametrizado (`?`). Nada de f-strings en SQL.
5. El frontend escapa todo dato dinámico con `escapeHtml` antes de `innerHTML`.
6. "Solo sale lo que entró": el único retiro es `POST /api/pagos/retirar/{compra_id}` = devolución total en MP de
   una compra propia acreditada, si el usuario aún tiene sus fichas. Las ganancias nunca salen como dinero.
7. Pagos: acreditar solo tras consultar a MP (approved + MXN + monto exacto + `external_reference`), idempotente por `mp_payment_id UNIQUE`.
8. Sesiones: token HMAC + `users.session_version`; logout incrementa la versión (revoca todos los tokens).
9. Nuevos endpoints sensibles → agregar prueba de ataque en `tests/test_seguridad.py`.

## Configuración (`.env`, nunca en git)
`APP_SECRET_KEY` (≥16 chars, aleatoria), `DATABASE_PATH`, `FICHAS_BIENVENIDA`, `MP_ACCESS_TOKEN`, `MP_MODO`,
`MP_WEBHOOK_SECRET`, `PUBLIC_BASE_URL`, `MP_*` límites. Ver `.env.example`.

## Notas
- El limitador de intentos vive en memoria de un proceso: correr con un solo worker o moverlo a Redis/BD.
- `casino_royal_stake.db` es la BD local; se migra sola al arrancar (agrega `session_version`).
