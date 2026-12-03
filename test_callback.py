"""Демонстрація перевірки callback без реальної оплати.

Запуск (сервер має працювати):  python test_callback.py <order_id>

Надсилає на /callback три повідомлення:
  1) від «зловмисника» — підписане чужим ключем  -> сервер має відповісти 400
  2) справжнє, але з підміненою сумою             -> 400 (підпис не зійдеться)
  3) коректно підписане нашим private_key          -> 200, замовлення стає paid
"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from app import liqpay, DB_PATH  # noqa: F401  (ключі беруться з того ж .env)
from liqpay import LiqPay

URL = os.environ.get("TEST_URL", "http://127.0.0.1:5000") + "/callback"


def post(data, signature):
    body = urllib.parse.urlencode({"data": data, "signature": signature}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, data=body)) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def main(order_id, amount):
    payload = {"version": 7, "public_key": liqpay.public_key, "action": "pay", "status": "success",
               "order_id": order_id, "amount": amount, "currency": "UAH", "payment_id": 999000111}

    attacker = LiqPay(liqpay.public_key, "sandbox_ATTACKER_GUESSED_KEY")
    d = attacker.encode(payload)
    print("1) підроблений підпис:      ", post(d, attacker.sign(d)))

    good = liqpay.encode(payload)
    sig = liqpay.sign(good)
    tampered = liqpay.encode({**payload, "amount": 1})
    print("2) підмінені дані, старий підпис:", post(tampered, sig))

    print("3) справжній callback:      ", post(good, sig))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: python test_callback.py <order_id> <amount>")
    main(sys.argv[1], float(sys.argv[2]))
