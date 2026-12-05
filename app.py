"""Сторінка донату для ЗСУ з оплатою через Stripe (тестовий режим: ключі sk_test_, реальні кошти не списуються).

Потік платежу:
 1. Користувач обирає суму -> POST /create.
 2. Сервер створює замовлення в БД (status = 'created') і через API Stripe (секретний ключ)
    створює Checkout Session з цією сумою; браузер переходить на сторінку оплати Stripe.
 3. Після оплати Stripe надсилає на /webhook подію checkout.session.completed
    із заголовком Stripe-Signature = HMAC-SHA256(webhook_secret, "t.тіло").
 4. Сервер перевіряє підпис і свіжість події, потім order_id, id сесії, суму й валюту.
    Лише тоді замовлення стає 'paid'.
 5. Сторінка /result показує «Дякуємо», тільки якщо в БД стоїть 'paid' — параметри адреси не враховуються.
"""
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

from stripe_client import SignatureError, Stripe

BASE = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env(BASE / ".env")

PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://127.0.0.1:5000").rstrip("/")
DB_PATH = Path(os.environ.get("DB_PATH", BASE / "donations.db"))
CURRENCY = "uah"
MIN_AMOUNT, MAX_AMOUNT = 50, 100_000      # мінімум Stripe для гривні ≈ еквівалент 0,50 $

stripe = Stripe(os.environ.get("STRIPE_SECRET_KEY", ""), os.environ.get("STRIPE_WEBHOOK_SECRET", ""))
app = Flask(__name__)


# ---------------- БД ----------------
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id        TEXT PRIMARY KEY,
            amount          REAL NOT NULL,
            currency        TEXT NOT NULL,
            donor           TEXT,
            status          TEXT NOT NULL,      -- created | processing | paid | failed
            session_id      TEXT,               -- id сесії Stripe Checkout (cs_test_...)
            payment_intent  TEXT,               -- id платежу Stripe (pi_...)
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS webhooks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            received_at TEXT NOT NULL,
            remote_ip   TEXT,
            valid       INTEGER NOT NULL,
            event_id    TEXT,
            event_type  TEXT,
            reason      TEXT,
            order_id    TEXT
        );
        """)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_webhook(valid, reason, event=None, order_id=None):
    with db() as con:
        con.execute("INSERT INTO webhooks(received_at, remote_ip, valid, event_id, event_type, reason, order_id) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (now(), request.remote_addr, int(valid), (event or {}).get("id"), (event or {}).get("type"),
                     reason, order_id))


def get_order(order_id):
    with db() as con:
        return con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()


def set_status(order_id, status, payment_intent=None):
    with db() as con:
        # оплачене замовлення вже ніщо не змінює (захист від повторів і плутанини порядку подій)
        con.execute("UPDATE orders SET status=?, payment_intent=COALESCE(?, payment_intent), updated_at=? "
                    "WHERE order_id=? AND status != 'paid'", (status, payment_intent, now(), order_id))


# ---------------- сторінки ----------------
@app.get("/")
def index():
    with db() as con:
        total = con.execute("SELECT COALESCE(SUM(amount),0) FROM orders WHERE status='paid'").fetchone()[0]
    return render_template("index.html", total=total, goal=10000, min_amount=MIN_AMOUNT)


@app.post("/create")
def create():
    try:
        amount = round(float(request.form.get("amount", "0")), 2)
    except ValueError:
        abort(400, "Некоректна сума")
    if not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        abort(400, f"Сума має бути від {MIN_AMOUNT} до 100 000 ₴")
    donor = (request.form.get("donor") or "").strip()[:60]

    order_id = "zsu-" + uuid.uuid4().hex[:16]     # унікальний номер замовлення
    with db() as con:
        con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?)",
                    (order_id, amount, CURRENCY, donor, "created", None, None, now(), now()))
    try:
        session = stripe.create_checkout(
            order_id=order_id, amount=amount, currency=CURRENCY,
            description="Донат на потреби ЗСУ" + (f" від {donor}" if donor else ""),
            success_url=f"{PUBLIC_URL}/result/{order_id}",
            cancel_url=f"{PUBLIC_URL}/result/{order_id}?canceled=1",
        )
    except RuntimeError as e:
        set_status(order_id, "failed")
        app.logger.error("Stripe: %s", e)
        return render_template("error.html", message="Не вдалося створити платіж у Stripe. Спробуйте пізніше."), 502
    with db() as con:
        con.execute("UPDATE orders SET session_id=?, updated_at=? WHERE order_id=?", (session["id"], now(), order_id))
    return redirect(session["url"], code=303)     # сторінка оплати Stripe Checkout


@app.post("/webhook")
def webhook():
    payload = request.get_data()                  # саме сирі байти: підпис рахується від них
    try:
        event = stripe.verify_webhook(payload, request.headers.get("Stripe-Signature", ""))
    except SignatureError as e:
        log_webhook(False, str(e))
        return "invalid signature", 400

    etype = event.get("type", "")
    obj = event.get("data", {}).get("object", {})
    if not etype.startswith("checkout.session."):
        log_webhook(True, "ignored", event)
        return "ok", 200

    order_id = (obj.get("metadata") or {}).get("order_id") or obj.get("client_reference_id")
    order = get_order(order_id) if order_id else None
    if order is None:
        log_webhook(False, "unknown order", event, order_id)
        return "unknown order", 404
    if obj.get("id") != order["session_id"]:
        log_webhook(False, "session mismatch", event, order_id)
        return "session mismatch", 400
    if obj.get("amount_total") != int(round(order["amount"] * 100)) or obj.get("currency") != order["currency"]:
        log_webhook(False, "amount mismatch", event, order_id)
        return "amount mismatch", 400

    if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        new = "paid" if obj.get("payment_status") == "paid" else "processing"
    elif etype in ("checkout.session.async_payment_failed", "checkout.session.expired"):
        new = "failed"
    else:
        log_webhook(True, "ignored", event, order_id)
        return "ok", 200
    set_status(order_id, new, obj.get("payment_intent"))
    log_webhook(True, f"ok: {etype.split('.')[-1]} -> {new}", event, order_id)
    return "ok", 200


@app.get("/result/<order_id>")
def result(order_id):
    order = get_order(order_id)
    if order is None:
        abort(404)
    return render_template("result.html", order=order, canceled=request.args.get("canceled") == "1")


@app.get("/api/status/<order_id>")
def api_status(order_id):
    order = get_order(order_id)
    if order is None:
        abort(404)
    return jsonify({"status": order["status"], "amount": order["amount"]})


@app.post("/api/recheck/<order_id>")
def recheck(order_id):
    """Резерв, якщо webhook не дійшов: сервер сам питає Stripe про стан сесії (запит із секретним ключем)."""
    order = get_order(order_id)
    if order is None or not order["session_id"]:
        abort(404)
    try:
        s = stripe.get_session(order["session_id"])
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 502
    if (s.get("payment_status") == "paid" and s.get("amount_total") == int(round(order["amount"] * 100))
            and s.get("currency") == order["currency"]):
        set_status(order_id, "paid", s.get("payment_intent"))
    return redirect(url_for("result", order_id=order_id))


@app.get("/admin")
def admin():
    """Журнал для демонстрації: замовлення та всі отримані webhook (і відхилені теж). Тільки локально."""
    if request.remote_addr not in ("127.0.0.1", "::1") or request.headers.get("X-Forwarded-For"):
        abort(403)
    with db() as con:
        orders = con.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 50").fetchall()
        hooks = con.execute("SELECT * FROM webhooks ORDER BY id DESC LIMIT 50").fetchall()
    return render_template("admin.html", orders=orders, webhooks=hooks)


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
