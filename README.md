# 🎰 Royal Stake MX — Casino & Sportsbook Escolar (Fichas Virtuales + Mercado Pago Checkout Pro)

Plataforma académica de entretenimiento inspirada en el sistema de diseño **dark-slate de Stake.com**, con **Blackjack Originals (3:2)**, **Tragaperras 5×3 de 9 líneas ("Cyber Olympus")**, **Apuestas Deportivas (Sencillas y Parlays con simulador en servidor)** y **Compra de Fichas con Mercado Pago Checkout Pro México**.

> **Regla principal inquebrantable (`SOLO ENTRA DINERO`):**
> Las fichas son **100% virtuales** y exclusivas para entretenimiento dentro del casino escolar. Regla "solo sale lo que entró": en **Caja → Mis compras** puedes pedir la devolución completa de una compra (Mercado Pago regresa el pago a la misma tarjeta) si todavía tienes esas fichas. Los premios nunca se cobran en dinero. Las fichas compradas y las de regalo se guardan en el mismo saldo (`users.fichas`).

---

## 1. Arquitectura y Seguridad del Saldo

- **Backend:** Python 3.11 + **FastAPI** + **SQLite** (modo WAL + transacciones serializadas `BEGIN IMMEDIATE`).
- **Frontend:** SPA reactiva en HTML5, CSS3 (sistema de diseño inspirado en Stake: `#0f212e`, `#1a2c38`, `#213743`, `#00e701`, `#1475e1`) y JavaScript modular + sintetizador de sonido Web Audio API.
- **Dónde vive y cómo cambia el saldo:**
  - El saldo vive **únicamente en el servidor**, en la columna `fichas` de la tabla `users` (respaldado por una bitácora contable inmutable en `movimientos_fichas`).
  - El navegador **jamás** guarda el saldo en `localStorage` ni envía saldos nuevos, cartas, giros ni estados de pago. Todos los esquemas Pydantic usan `extra="forbid"` para rechazar cualquier campo inyectado desde DevTools.
  - Todo el azar (baraja de 4 mazos de Blackjack con carta oculta del crupier, matriz 5×3 de Tragaperras y simulación de partidos deportivos) se ejecuta en el servidor con `secrets.SystemRandom()`.

---

## 2. Seguridad de Mercado Pago Checkout Pro

1. **Cero datos de tarjeta en el sitio:** Al comprar, el servidor crea una preferencia en `POST /checkout/preferences` con `external_reference = compra.id` y redirige al usuario a Mercado Pago (`sandbox_init_point` cuando `MP_MODO=prueba`, `init_point` cuando `MP_MODO=real`).
2. **Regla HTTP vs HTTPS:** `notification_url` (`/api/pagos/webhook`) y `auto_return="approved"` se envían **únicamente** cuando `PUBLIC_BASE_URL` inicia con `https://`. En `http://localhost:8000` se omiten automáticamente para compatibilidad total local.
3. **Verificación directa servidor-a-servidor:**
   - El navegador solo puede pedir `POST /api/pagos/verificar/{compra_id}` (*"revisa mi compra X"*).
   - El servidor consulta directamente la API de Mercado Pago (`GET /v1/payments/{id}` o `/v1/payments/search?external_reference=...`) usando `MP_ACCESS_TOKEN`.
   - Acredita fichas **solo si**: `status == "approved"`, `currency_id == "MXN"`, `transaction_amount == compra.pesos` (monto exacto del paquete) y `external_reference == compra.id`.
4. **Idempotencia estricta:** Columna `mp_payment_id TEXT UNIQUE` + transacción atómica `BEGIN IMMEDIATE` garantizan que cada compra se acredite **una sola vez**, aunque lleguen múltiples webhooks o se recargue la página.
5. **Webhook autenticado y contracargos:**
   - `/api/pagos/webhook` valida `x-signature` con `HMAC-SHA256` sobre `"id:{data.id};request-id:{x-request-id};ts:{ts};"` cuando `MP_WEBHOOK_SECRET` está definido, y después vuelve a consultar el pago en la API de Mercado Pago.
   - Si un pago acreditado pasa a `refunded` o `charged_back`, el servidor cambia la compra a `devuelta` y **retira las fichas** correspondientes una sola vez.
6. **Aislamiento y límites:**
   - Un usuario no puede ver ni verificar compras de otro (`403 Forbidden`).
   - Límite máximo diario configurable por cuenta (`MP_MAX_DIARIO_MXN`, por defecto `500` pesos) y límite de intentos de compra por hora (`MP_MAX_INTENTOS_HORA`, por defecto `10`).

---

## 3. Ejecución Rápida y Pruebas Automáticas

### Instalar (una sola vez, Python 3.11+)
Desde la carpeta del proyecto:
```powershell
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```
En `.env`, pon en `APP_SECRET_KEY` una clave aleatoria generada con:
```powershell
venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```
Si la dejas vacía el casino funciona igual, pero las sesiones se cierran al reiniciar el servidor.

### Iniciar el casino en local
```powershell
venv\Scripts\python.exe run.py
```
Abre en tu navegador: `http://localhost:8000`

### Ejecutar las pruebas automáticas (sin internet, con Mercado Pago simulado)
```powershell
venv\Scripts\python.exe -m pytest -v
```
Incluye `tests/test_seguridad.py` con los ataques probados. La auditoría completa está en [`SECURITY.md`](SECURITY.md).

---

## 4. Guía Paso a Paso: Cómo Probar Mercado Pago en Modo de Prueba en tu Compu

Sigue estos pasos sencillos para probar compras de prueba reales en Sandbox sin usar dinero real:

### Paso 1: Crear tu aplicación Checkout Pro en Mercado Pago Developers
1. Entra a [Mercado Pago Developers](https://www.mercadopago.com.mx/developers/panel/app) e inicia sesión con tu cuenta de Mercado Pago México.
2. Haz clic en **"Crear aplicación"**.
3. Ponle un nombre (por ejemplo, `Casino Escolar Fichas`), elige **Pagos online → Checkout Pro** (sin plataforma e-commerce prearmada) y crea la aplicación.

### Paso 2: Copiar tus Credenciales de Prueba (`TEST-...`)
1. Dentro de tu aplicación, en el menú izquierdo entra a **Credenciales de prueba** (Sandbox).
2. Copia el **Access Token** de prueba (empieza con `TEST-...` o el token de la sección *Credenciales de prueba*).
3. En la carpeta del proyecto, copia `.env.example` a `.env` (este archivo ya está en `.gitignore` para que nunca se suba a Git):
   ```powershell
   Copy-Item .env.example .env
   ```
4. Edita `.env` y pega tu token:
   ```env
   MP_ACCESS_TOKEN=TEST-tu-access-token-de-prueba-aqui
   MP_MODO=prueba
   PUBLIC_BASE_URL=http://localhost:8000
   MP_FICHAS_POR_PESO=20
   MP_PAQUETES_MXN=50,100,200
   MP_MAX_DIARIO_MXN=500
   ```
5. Reinicia el servidor (`python run.py`).

### Paso 3: Crear un Comprador de Prueba (¡MUY IMPORTANTE!)
> Mercado Pago **no permite** que te pagues a ti mismo con la misma cuenta dueña de la aplicación.

1. En el panel de tu aplicación en Mercado Pago Developers, ve en el menú izquierdo a **Cuentas de prueba** (Test accounts).
2. Haz clic en **"Crear cuenta de prueba"**, selecciona país **México** y guarda el **Usuario (correo de prueba `@testuser.com`)** y la **Contraseña** que te genera Mercado Pago.

### Paso 4: Pagar en una Ventana de Incógnito y presionar "Revisar"
1. En tu navegador normal entra a `http://localhost:8000`, regístrate en el casino y ve a **💳 Comprar Fichas** (verás la etiqueta amarilla **🧪 MODO DE PRUEBA**).
2. Elige un paquete (por ejemplo, **$100 MXN → 2,000 Fichas**), marca la casilla obligatoria (+18) y haz clic en **"Ir a Pagar con Mercado Pago"** *(o regresa y usa el botón **📋 Link Pago** en la tabla "Mis Compras")*.
3. Abre una **Ventana de Incógnito** (`Ctrl + Shift + N`), pega ahí el enlace del Checkout Pro de prueba (`sandbox.mercadopago.com.mx/...`) e **inicia sesión con el Comprador de Prueba** que creaste en el Paso 3 (**NO** con tu cuenta personal real).
4. Completa el pago usando cualquiera de las [tarjetas de prueba de Mercado Pago México](https://www.mercadopago.com.mx/developers/es/docs/checkout-pro/additional-content/your-integrations/test/cards):
   - Para **Pago Aprobado**: Titular `APRO`, vencimiento futuro (ej. `11/29`), CVV `123`.
   - Para **Pago Rechazado**: Titular `OTHE`, vencimiento futuro, CVV `123`.
5. Vuelve a tu pestaña de `http://localhost:8000` → sección **Comprar Fichas** → en la tabla **"Mis Compras de Fichas"** presiona el botón **🔄 Revisar**.
6. Tu servidor consultará el pago directamente en la API de Mercado Pago, cambiará el estado a **`ACREDITADA`** y sumará las `+2,000 Fichas` a tu saldo al instante.
