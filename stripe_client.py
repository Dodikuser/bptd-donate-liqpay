"""Мінімальний клієнт Stripe без SDK: створення Checkout Session і перевірка підпису webhook.

Підпис webhook (заголовок Stripe-Signature: "t=<час>,v1=<підпис>"):
    v1 = HEX( HMAC-SHA256( webhook_secret, f"{t}.{тіло_запиту}" ) )
webhook_secret (whsec_...) знають лише Stripe і наш сервер.
"""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.stripe.com/v1"
TOLERANCE = 300          # секунд: старіші webhook вважаються повтором (replay) і відхиляються


class SignatureError(Exception):
    pass


class Stripe:
    def __init__(self, secret_key: str, webhook_secret: str):
        if not secret_key.startswith("sk_test_"):
            raise ValueError("Потрібен тестовий секретний ключ sk_test_... у .env (STRIPE_SECRET_KEY)")
        if not webhook_secret.startswith("whsec_"):
            raise ValueError("Потрібен секрет webhook whsec_... у .env (STRIPE_WEBHOOK_SECRET)")
        self._key = secret_key
        self._whsec = webhook_secret

    # ---------- запити до API (сервер -> Stripe) ----------
    def _call(self, method: str, path: str, params: dict | None = None) -> dict:
        body = urllib.parse.urlencode(params or {}).encode() if method == "POST" else None
        req = urllib.request.Request(API + path, data=body, method=method,
                                     headers={"Authorization": f"Bearer {self._key}"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Stripe API {e.code}: {e.read().decode()[:300]}") from None

    def create_checkout(self, *, order_id: str, amount: float, currency: str, description: str,
                        success_url: str, cancel_url: str) -> dict:
        """Створює сторінку оплати Stripe Checkout. Сума — у копійках (найменших одиницях валюти)."""
        return self._call("POST", "/checkout/sessions", {
            "mode": "payment",
            "line_items[0][quantity]": 1,
            "line_items[0][price_data][currency]": currency,
            "line_items[0][price_data][unit_amount]": int(round(amount * 100)),
            "line_items[0][price_data][product_data][name]": description,
            "client_reference_id": order_id,
            "metadata[order_id]": order_id,
            "payment_intent_data[metadata][order_id]": order_id,
            "success_url": success_url,
            "cancel_url": cancel_url,
            "locale": "auto",
        })

    def get_session(self, session_id: str) -> dict:
        return self._call("GET", "/checkout/sessions/" + urllib.parse.quote(session_id))

    # ---------- перевірка webhook (Stripe -> сервер) ----------
    def sign(self, payload: bytes, timestamp: int) -> str:
        signed = str(timestamp).encode() + b"." + payload
        return hmac.new(self._whsec.encode(), signed, hashlib.sha256).hexdigest()

    def verify_webhook(self, payload: bytes, header: str, now: int | None = None) -> dict:
        """Повертає подію, якщо підпис дійсний і свіжий, інакше SignatureError."""
        if not header:
            raise SignatureError("no Stripe-Signature header")
        parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
        ts = next((v for k, v in parts if k == "t"), None)
        sigs = [v for k, v in parts if k == "v1"]
        if not ts or not ts.isdigit() or not sigs:
            raise SignatureError("malformed header")
        expected = self.sign(payload, int(ts))
        if not any(hmac.compare_digest(expected, s) for s in sigs):   # порівняння за сталий час
            raise SignatureError("bad signature")
        if abs((now or int(time.time())) - int(ts)) > TOLERANCE:
            raise SignatureError("timestamp outside tolerance")
        return json.loads(payload.decode("utf-8"))
