"""Cliente de Mercado Pago Checkout Pro (HTTP real y Simulador sin internet para pruebas)."""

from __future__ import annotations

import secrets
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Optional

import httpx


class MercadoPagoAPIError(Exception):
    """Error al comunicarse con la API de Mercado Pago."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class MercadoPagoGateway(ABC):
    @abstractmethod
    def create_preference(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def get_payment(self, payment_id: str, access_token: str) -> Optional[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def search_payments_by_reference(
        self, external_reference: str, access_token: str
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def refund_payment(self, payment_id: str, access_token: str, idempotency_key: str) -> dict[str, Any]:
        """Devolución total del pago (POST /v1/payments/{id}/refunds)."""
        raise NotImplementedError


class HttpMercadoPagoClient(MercadoPagoGateway):
    """Cliente real contra https://api.mercadopago.com usando el token secreto del servidor."""

    def __init__(self, base_url: str = "https://api.mercadopago.com", timeout: float = 15.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _headers(self, access_token: str, idempotency_key: Optional[str] = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key
        return headers

    def create_preference(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        idem = payload.get("external_reference") or secrets.token_hex(12)
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.base_url}/checkout/preferences",
                    json=payload,
                    headers=self._headers(access_token, idempotency_key=str(idem)),
                )
        except httpx.RequestError as exc:
            raise MercadoPagoAPIError(
                f"No se pudo conectar con Mercado Pago: {exc}", status_code=502
            ) from exc

        if resp.status_code >= 400:
            raise MercadoPagoAPIError(
                f"Mercado Pago rechazó crear la preferencia (HTTP {resp.status_code}): {resp.text}",
                status_code=502,
            )
        return resp.json()

    def get_payment(self, payment_id: str, access_token: str) -> Optional[dict[str, Any]]:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(
                    f"{self.base_url}/v1/payments/{payment_id}",
                    headers=self._headers(access_token),
                )
        except httpx.RequestError as exc:
            raise MercadoPagoAPIError(
                f"No se pudo consultar el pago en Mercado Pago: {exc}", status_code=502
            ) from exc

        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise MercadoPagoAPIError(
                f"Error al consultar pago en Mercado Pago (HTTP {resp.status_code}).",
                status_code=502,
            )
        return resp.json()

    def search_payments_by_reference(
        self, external_reference: str, access_token: str
    ) -> list[dict[str, Any]]:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(
                    f"{self.base_url}/v1/payments/search",
                    params={
                        "external_reference": external_reference,
                        "sort": "date_created",
                        "criteria": "desc",
                    },
                    headers=self._headers(access_token),
                )
        except httpx.RequestError as exc:
            raise MercadoPagoAPIError(
                f"No se pudo buscar pagos en Mercado Pago: {exc}", status_code=502
            ) from exc

        if resp.status_code >= 400:
            raise MercadoPagoAPIError(
                f"Error en búsqueda de pagos Mercado Pago (HTTP {resp.status_code}).",
                status_code=502,
            )
        data = resp.json()
        results = data.get("results")
        return results if isinstance(results, list) else []

    def refund_payment(self, payment_id: str, access_token: str, idempotency_key: str) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.base_url}/v1/payments/{payment_id}/refunds",
                    json={},
                    headers=self._headers(access_token, idempotency_key=idempotency_key),
                )
        except httpx.RequestError as exc:
            raise MercadoPagoAPIError(f"No se pudo conectar con Mercado Pago: {exc}", status_code=502) from exc
        if resp.status_code >= 400:
            raise MercadoPagoAPIError(
                f"Mercado Pago rechazó la devolución (HTTP {resp.status_code}).", status_code=502
            )
        return resp.json()


class SimulatedMercadoPagoClient(MercadoPagoGateway):
    """Simulador en memoria de Mercado Pago (100% sin internet) para pruebas automáticas."""

    def __init__(self) -> None:
        self.preferences: dict[str, dict[str, Any]] = {}
        self.last_preference_payload: Optional[dict[str, Any]] = None
        self.payments: dict[str, dict[str, Any]] = {}
        self._seq = 900000
        self.fail_refunds = False

    def create_preference(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        if not access_token:
            raise MercadoPagoAPIError("Access token faltante", status_code=401)
        self.last_preference_payload = payload
        pref_id = f"pref_sim_{secrets.token_hex(6)}"
        record = {
            "id": pref_id,
            "external_reference": payload.get("external_reference"),
            "items": payload.get("items", []),
            "back_urls": payload.get("back_urls", {}),
            "init_point": f"https://www.mercadopago.com.mx/checkout/v1/redirect?pref_id={pref_id}",
            "sandbox_init_point": (
                f"https://sandbox.mercadopago.com.mx/checkout/v1/redirect?pref_id={pref_id}"
            ),
        }
        self.preferences[pref_id] = record
        return record

    def simulate_payment(
        self,
        external_reference: str,
        transaction_amount: float,
        status: str = "approved",
        currency_id: str = "MXN",
        payment_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Registra o actualiza un pago dentro del Mercado Pago simulado."""
        if payment_id is None:
            self._seq += 1
            payment_id = str(self._seq)
        payment = {
            "id": int(payment_id) if str(payment_id).isdigit() else str(payment_id),
            "status": status,
            "currency_id": currency_id,
            "transaction_amount": float(transaction_amount),
            "external_reference": external_reference,
            "date_created": datetime.now(timezone.utc).isoformat(),
        }
        self.payments[str(payment_id)] = payment
        return payment

    def update_payment_status(self, payment_id: str, new_status: str) -> dict[str, Any]:
        key = str(payment_id)
        if key not in self.payments:
            raise KeyError(f"Pago simulado {payment_id} no existe")
        self.payments[key]["status"] = new_status
        return self.payments[key]

    def get_payment(self, payment_id: str, access_token: str) -> Optional[dict[str, Any]]:
        if not access_token:
            raise MercadoPagoAPIError("Access token faltante", status_code=401)
        return self.payments.get(str(payment_id))

    def search_payments_by_reference(
        self, external_reference: str, access_token: str
    ) -> list[dict[str, Any]]:
        if not access_token:
            raise MercadoPagoAPIError("Access token faltante", status_code=401)
        matches = [
            p
            for p in self.payments.values()
            if str(p.get("external_reference")) == str(external_reference)
        ]
        matches.sort(key=lambda item: item.get("date_created", ""), reverse=True)
        return matches

    def refund_payment(self, payment_id: str, access_token: str, idempotency_key: str) -> dict[str, Any]:
        if not access_token:
            raise MercadoPagoAPIError("Access token faltante", status_code=401)
        payment = self.payments.get(str(payment_id))
        if self.fail_refunds or payment is None or payment["status"] != "approved":
            raise MercadoPagoAPIError("Pago no reembolsable", status_code=502)
        payment["status"] = "refunded"
        return {"id": int(self._seq), "payment_id": payment["id"], "status": "approved"}
