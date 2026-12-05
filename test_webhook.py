"""Перевірка захисту /webhook: проходить лише подія з правильним підписом Stripe-Signature.

Запуск (сервер app.py має працювати):
    python test_webhook.py                 # створює тестове замовлення в БД і перевіряє на ньому
    python test_webhook.py <order_id>      # перевіряє на вже створеному замовленні (через Stripe Checkout)

Скрипт сам підписує події секретом STRIPE_WEBHOOK_SECRET із .env так само, як це робить Stripe.
"""
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

import app as server   # беремо ті самі налаштування (.env, шлях до БД)
from stripe_client import Stripe

URL = "http://127.0.0.1:5000/webhook"
real = server.stripe                                     # знає справжній whsec
attacker = Stripe("sk_test_fake", "whsec_attacker_guess")  # не знає секрету


def order_for_test():
    if len(sys.argv) > 1:
        with sqlite3.connect(server.DB_PATH) as con:
            con.row_factory = sqlite3.Row
            o = con.execute("SELECT * FROM orders WHERE order_id=?", (sys.argv[1],)).fetchone()
        if o is None:
            sys.exit("Замовлення не знайдено")
        return o["order_id"], o["amount"], o["session_id"]
    oid, amount, sid = "zsu-" + uuid.uuid4().hex[:16], 100.0, "cs_test_local_" + uuid.uuid4().hex[:12]
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with sqlite3.connect(server.DB_PATH) as con:
        con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?)",
                    (oid, amount, "uah", "test_webhook", "created", sid, None, ts, ts))
    return oid, amount, sid


def event(oid, sid, amount_kop, status="paid"):
    return json.dumps({
        "id": "evt_test_" + uuid.uuid4().hex[:12], "object": "event", "type": "checkout.session.completed",
        "data": {"object": {"id": sid, "object": "checkout.session", "amount_total": amount_kop, "currency": "uah",
                            "payment_status": status, "payment_intent": "pi_test_" + uuid.uuid4().hex[:12],
                            "client_reference_id": oid, "metadata": {"order_id": oid}}},
    }, separators=(",", ":")).encode()


def header(client, body, t=None):
    t = t or int(time.time())
    return f"t={t},v1={client.sign(body, t)}"


def send(title, body, sig):
    req = urllib.request.Request(URL, data=body, method="POST", headers={"Content-Type": "application/json"})
    if sig:
        req.add_header("Stripe-Signature", sig)
    try:
        with urllib.request.urlopen(req) as r:
            code, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode()
    print(f"{title:<48} -> HTTP {code} {text}")


def status(oid):
    with sqlite3.connect(server.DB_PATH) as con:
        return con.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()[0]


oid, amount, sid = order_for_test()
kop = int(round(amount * 100))
print(f"Замовлення {oid}, сума {amount:.2f} UAH, сесія {sid}, статус: {status(oid)}\n")

good = event(oid, sid, kop)
send("1) без заголовка Stripe-Signature", good, None)
send("2) підпис чужим секретом (підробка)", good, header(attacker, good))
tampered = good.replace(b'"amount_total":%d' % kop, b'"amount_total":100')
send("3) тіло змінено після підпису (сума 1 грн)", tampered, header(real, good))
send("4) правильний підпис, але старий час (replay)", good, header(real, good, int(time.time()) - 3600))
cheap = event(oid, sid, 100)
send("5) правильний підпис, але сума не та", cheap, header(real, cheap))
print(f"   статус після атак: {status(oid)}\n")
send("6) справжня подія з дійсним підписом", good, header(real, good))
send("7) повтор тієї ж події (ідемпотентність)", good, header(real, good))
print(f"   статус: {status(oid)}")
