"""Мінімальний клієнт LiqPay API v3: підпис запитів і перевірка підпису callback.

Підпис LiqPay:  signature = base64( sha3-256( private_key + data + private_key ) ), версія API 7
де data = base64( json_параметрів ).
"""
import base64
import hashlib
import hmac
import json
import urllib.parse
import urllib.request

CHECKOUT_URL = "https://www.liqpay.ua/api/3/checkout"
API_URL = "https://www.liqpay.ua/api/request"
API_VERSION = 7


class LiqPay:
    def __init__(self, public_key: str, private_key: str):
        if not public_key or not private_key:
            raise ValueError("LIQPAY_PUBLIC_KEY і LIQPAY_PRIVATE_KEY мають бути задані у .env")
        self.public_key = public_key
        self._private_key = private_key

    # ---------- підпис ----------
    def sign(self, data: str) -> str:
        raw = (self._private_key + data + self._private_key).encode("utf-8")
        return base64.b64encode(hashlib.sha3_256(raw).digest()).decode("ascii")

    @staticmethod
    def encode(params: dict) -> str:
        return base64.b64encode(json.dumps(params, ensure_ascii=False).encode("utf-8")).decode("ascii")

    @staticmethod
    def decode(data: str) -> dict:
        return json.loads(base64.b64decode(data).decode("utf-8"))

    def verify(self, data: str, signature: str) -> bool:
        """Порівняння в постійному часі, щоб не давати атакувальнику підказок через timing."""
        if not data or not signature:
            return False
        return hmac.compare_digest(self.sign(data), signature)

    # ---------- ініціація платежу ----------
    def checkout_form(self, params: dict) -> dict:
        """Повертає поля data і signature для форми, що відправляється на CHECKOUT_URL."""
        full = {"version": API_VERSION, "public_key": self.public_key, **params}
        data = self.encode(full)
        return {"action_url": CHECKOUT_URL, "data": data, "signature": self.sign(data)}

    # ---------- запит статусу (сервер -> LiqPay) ----------
    def status(self, order_id: str) -> dict:
        data = self.encode({"version": API_VERSION, "public_key": self.public_key, "action": "status", "order_id": order_id})
        body = urllib.parse.urlencode({"data": data, "signature": self.sign(data)}).encode()
        with urllib.request.urlopen(urllib.request.Request(API_URL, data=body), timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
