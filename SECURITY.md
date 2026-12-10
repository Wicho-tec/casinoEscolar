# Auditoría de Seguridad — Royal Stake MX

Fecha: 2026-12-05 · Alcance: `backend/`, `frontend/`, configuración (`.env.example`).

## Resumen

El diseño base ya era sólido: el saldo vive solo en el servidor, todo el azar ocurre en el servidor, los esquemas
Pydantic rechazan campos extra (`extra="forbid"`), todas las consultas SQL usan parámetros (`?`), los
movimientos de saldo usan transacciones `BEGIN IMMEDIATE` y el único retiro es la devolución en Mercado Pago de una compra propia (ver abajo).
Aun así se encontraron **8 fallos**, todos corregidos y cubiertos por pruebas en `tests/test_seguridad.py`.

| ID | Severidad | Fallo | Ataque que permitía |
|----|-----------|-------|---------------------|
| SEC-01 | **Crítica** | Clave de sesión por defecto publicada en `.env.example` | Entrar a **cualquier cuenta** |
| SEC-02 | Alta | Login sin límite de intentos | Adivinar contraseñas por fuerza bruta |
| SEC-03 | Alta | Logout no invalidaba el token (válido 7 días) | Reusar una sesión robada/copiada |
| SEC-04 | Media | Webhook aceptaba cualquier texto como id de pago | Hacer que el servidor llamara otras rutas de la API de Mercado Pago con su token |
| SEC-05 | Media | Bono gratuito reclamable sin límite | Fichas infinitas gratis |
| SEC-06 | Media | Contraseñas >72 bytes provocaban error 500 | Errores internos / caída de la petición |
| SEC-07 | Baja | Sin cabeceras de seguridad (CSP, anti-iframe) | Clickjacking; sin defensa extra contra XSS |
| SEC-08 | Baja | `/docs` y `/openapi.json` públicos; contraseña mínima de 6; enumeración de usuarios por tiempo de respuesta | Reconocimiento de la API y de usuarios |

---

## Detalle de cada fallo y su arreglo

### SEC-01 — Clave secreta por defecto (Crítica)
**Fallo.** Las sesiones son tokens firmados con HMAC usando `APP_SECRET_KEY`. El archivo `.env.example` traía
`APP_SECRET_KEY=cambia-esta-clave-secreta-escolar-2026`. Quien copiara el ejemplo a `.env` sin cambiarla dejaba la
clave pública: cualquiera podía firmar un token `{"uid": 1}` y entrar como el usuario 1 (o cualquier otro).

**Arreglo.** `backend/config.py` ignora la clave de ejemplo y cualquier clave de menos de 16 caracteres, y en su
lugar usa una clave aleatoria de 256 bits generada al arrancar (avisa en consola). `.env.example` ya no trae valor
y explica cómo generar una: `python -c "import secrets; print(secrets.token_hex(32))"`.

**Prueba.** `test_token_falsificado_o_alterado_no_da_acceso`, `test_clave_por_defecto_de_env_example_se_ignora`.

### SEC-02 — Fuerza bruta en login (Alta)
**Fallo.** `/api/auth/login` aceptaba intentos ilimitados.

**Arreglo.** `_Throttle` en `backend/main.py` (ventana deslizante en memoria):
- 5 fallos por usuario en 15 min → bloqueo (429) de ese usuario por 15 min.
- 20 fallos por IP en 15 min → bloqueo de esa IP.
- 5 registros por IP por hora (evita crear cuentas en masa para acumular bonos de bienvenida).
- Si el usuario no existe se compara contra un hash falso, así el tiempo de respuesta no revela qué usuarios existen.

**Prueba.** `test_fuerza_bruta_bloquea_login`.
**Límite conocido.** El contador vive en memoria de un proceso; con varios workers o instancias hay que moverlo a Redis o a la BD.

### SEC-03 — Sesiones no revocables (Alta)
**Fallo.** Logout solo borraba la cookie; el token seguía siendo válido 7 días. Si alguien lo copiaba (equipo
compartido, DevTools, cabecera `Authorization`), podía seguir usándolo.

**Arreglo.** Nueva columna `users.session_version` (migración automática en `init_db`). El token incluye `sv`;
cada petición compara `sv` con la BD. Logout incrementa `session_version`, lo que invalida **todos** los tokens
anteriores de ese usuario.

**Prueba.** `test_logout_revoca_el_token_en_servidor`.

### SEC-04 — id de pago sin validar en el webhook (Media)
**Fallo.** `/api/pagos/webhook` es público y el `data.id` recibido se pegaba en la URL
`https://api.mercadopago.com/v1/payments/{id}` con el Access Token del casino. Un id como `../../users/me`
hacía que el servidor consultara otras rutas de Mercado Pago con su token.

**Arreglo.** Solo se aceptan ids numéricos (`^[0-9]{1,20}$`); el resto se ignora sin llamar a Mercado Pago.

**Prueba.** `test_webhook_rechaza_ids_con_ruta`.

### SEC-05 — Bono gratis ilimitado (Media)
**Fallo.** `/api/auth/bono-gratis` daba +250 fichas cada vez que el saldo bajaba de 100. La columna
`ultimo_bono_gratis` se guardaba pero nunca se revisaba.

**Arreglo.** Ahora se puede reclamar una vez cada 24 h (429 si no). La transacción `BEGIN IMMEDIATE` garantiza
que peticiones simultáneas solo entreguen un bono.

**Prueba.** `test_bono_concurrente_solo_se_entrega_una_vez` (8 peticiones en paralelo → 1 éxito).

### SEC-06 — Contraseñas largas causaban error 500 (Media)
**Fallo.** bcrypt 5 lanza excepción con contraseñas de más de 72 bytes; el esquema permitía 128 caracteres
(o 72 caracteres con acentos = hasta 144 bytes) → error 500 al registrarse.

**Arreglo.** Validador en `AuthPayload` que limita a 72 bytes (422 con mensaje claro).

**Prueba.** `test_registro_valida_contrasena`.

### SEC-07 — Cabeceras de seguridad (Baja)
**Arreglo.** Middleware que agrega a toda respuesta: `Content-Security-Policy` (solo scripts propios, sin
iframes externos), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`,
`Permissions-Policy`, y `Cache-Control: no-store` en `/api/*` (no guardar saldo/datos en caché).

**Prueba.** `test_cabeceras_de_seguridad_y_sin_docs`; además se verificó en navegador que la CSP no rompe la interfaz.

### SEC-08 — Endurecimiento menor (Baja)
- `/docs`, `/redoc` y `/openapi.json` desactivados.
- Contraseña mínima de **8** caracteres al registrarse (los usuarios existentes con 6–7 siguen pudiendo entrar).

---

## Ataques probados que el sistema ya resistía (sin cambios)

| Ataque | Resultado |
|--------|-----------|
| Enviar `{"bet": 10, "fichas": 999999}` o `payout`/`odds` en el cuerpo | 422 — campos extra prohibidos |
| Apuesta negativa, cero, decimal o mayor al saldo | 422 / 400 — saldo intacto |
| Mercado o partido inventado en deportes | 400 / 404 |
| Paquete de compra con precio inventado (`pesos: 1`) | 400 — solo paquetes de la config |
| Usar la mano de Blackjack, boleto o compra de otro usuario | 404 / 403 |
| Ver el historial de otro usuario | Solo se devuelve el del dueño del token |
| Modificar el `uid` dentro del token | Firma HMAC inválida → no autenticado |
| Muchas apuestas en paralelo para dejar saldo negativo | Transacción serializada; saldo ≥ 0 |
| Inyección SQL en usuario (`x' OR '1'='1`) | 400 — regex de usuario + consultas parametrizadas |
| XSS en historial/feed | El frontend escapa todo con `escapeHtml` |
| Webhook falso de Mercado Pago / pago reutilizado / monto distinto | El servidor consulta el pago real a MP; idempotente (pruebas 1–11 originales) |
| Endpoint `/api/retirar` (retiro libre) | No existe (404) |
| Retirar ganancias / monto inventado (`{"pesos": 9999}`) | El retiro solo devuelve una compra acreditada completa; el monto sale de la BD, no del cliente |
| Retirar la compra de otro usuario | 404 (se filtra por `user_id`) |
| Retirar la misma compra dos veces / 8 peticiones en paralelo | Se reserva en `BEGIN IMMEDIATE` (estado `devuelta` + fichas descontadas) antes de llamar a MP → solo 1 pasa |
| Retirar sin tener las fichas de esa compra | 400 — saldo ≥ fichas de la compra |
| MP rechaza la devolución | Se regresan fichas y estado; si fue timeout, se consulta el pago antes de regresar |
| Abusar de la ventaja de los juegos | RTP tragaperras ≈ 71 % (200 000 giros simulados); momios deportivos con margen de casa (suma de probabilidades > 1); Blackjack S17 3:2 sin split |

## Cómo verificar

```powershell
venv\Scripts\python.exe -m pytest -v
```

30 pruebas: 13 originales + 17 de ataque en `tests/test_seguridad.py` (incluye 5 del retiro).

## Recomendaciones para el despliegue en la nube

1. Definir `APP_SECRET_KEY` aleatoria en las variables del servicio (si no, cada reinicio cierra todas las sesiones).
2. Servir con HTTPS (`PUBLIC_BASE_URL=https://...`) → la cookie se marca `Secure` automáticamente.
3. Definir `MP_WEBHOOK_SECRET` para validar la firma de Mercado Pago.
4. Si se usan varias instancias, mover el limitador de intentos a Redis/BD y ejecutar uvicorn con
   `--proxy-headers --forwarded-allow-ips=<IP del balanceador>` para que la IP del cliente sea la real.
5. SQLite no es adecuado para varias instancias; usar Postgres en ese caso.
