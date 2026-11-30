"""Сторінка донату для ЗСУ з оплатою через LiqPay (тестовий режим, sandbox).

Потік платежу:
 1. Користувач обирає суму -> POST /create.
 2. Сервер створює замовлення в БД (status = 'created'), формує data + signature
    приватним ключем і відправляє браузер на сторінку оплати LiqPay.
 3. Після оплати LiqPay надсилає на server_url (POST /callback) data + signature.
 4. Сервер перевіряє підпис, public_key, order_id і суму. Лише тоді замовлення стає 'paid'.
 5. Сторінка /result показує «Дякуємо», тільки якщо в БД стоїть статус 'paid',
    тобто тільки після перевіреного callback. Параметри в адресі result_url не враховуються.
"""
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

from liqpay import LiqPay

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
MIN_AMOUNT, MAX_AMOUNT = 1, 100_000
PAID_STATUSES = {"success", "sandbox"}          # 'sandbox' — успішний тестовий платіж
FAIL_STATUSES = {"failure", "error", "reversed"}

liqpay = LiqPay(os.environ.get("LIQPAY_PUBLIC_KEY", ""), os.environ.get("LIQPAY_PRIVATE_KEY", ""))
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
            order_id     TEXT PRIMARY KEY,
            amount       REAL NOT NULL,
            currency     TEXT NOT NULL,
            donor        TEXT,
            status       TEXT NOT NULL,          -- created | paid | failed | processing
            liqpay_status TEXT,
            payment_id   TEXT,
            created_at   TEXT NOT NULL,
            updated_at   TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS callbacks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            received_at TEXT NOT NULL,
            remote_ip   TEXT,
            valid       INTEGER NOT NULL,
            reason      TEXT,
            order_id    TEXT,
            payload     TEXT
        );
        """)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_callback(valid, reason, order_id=None, payload=None):
    with db() as con:
        con.execute("INSERT INTO callbacks(received_at, remote_ip, valid, reason, order_id, payload) VALUES (?,?,?,?,?,?)",
                    (now(), request.remote_addr, int(valid), reason, order_id, payload))


# ---------------- сторінки ----------------
@app.get("/")
def index():
    with db() as con:
        total = con.execute("SELECT COALESCE(SUM(amount),0) FROM orders WHERE status='paid'").fetchone()[0]
    return render_template("index.html", total=total, goal=10000)


@app.post("/create")
def create():
    try:
        amount = round(float(request.form.get("amount", "0")), 2)
    except ValueError:
        abort(400, "Некоректна сума")
    if not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        abort(400, "Сума має бути від 1 до 100 000 ₴")
    donor = (request.form.get("donor") or "").strip()[:60]

    order_id = "zsu-" + uuid.uuid4().hex[:16]     # унікальний, тому повторна оплата одного замовлення неможлива
    with db() as con:
        con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?)",
                    (order_id, amount, "UAH", donor, "created", None, None, now(), now()))

    form = liqpay.checkout_form({
        "action": "pay",
        "amount": amount,
        "currency": "UAH",
        "description": "Донат на потреби ЗСУ" + (f" від {donor}" if donor else ""),
        "order_id": order_id,
        "language": "uk",
        "sandbox": 1,                                         # тестовий режим, без реальних списань
        "result_url": f"{PUBLIC_URL}/result/{order_id}",
        "server_url": f"{PUBLIC_URL}/callback",
    })
    return render_template("redirect.html", **form)


@app.post("/callback")
def callback():
    data = request.form.get("data", "")
    signature = request.form.get("signature", "")

    # 1. Підпис: тільки LiqPay знає наш private_key, тож підробити його неможливо.
    if not liqpay.verify(data, signature):
        log_callback(False, "bad signature", payload=data[:2000])
        return "invalid signature", 400

    try:
        info = liqpay.decode(data)
    except Exception:
        log_callback(False, "bad data")
        return "bad data", 400

    order_id = info.get("order_id")
    # 2. Платіж має стосуватися саме нашого магазину.
    if info.get("public_key") != liqpay.public_key:
        log_callback(False, "foreign public_key", order_id, data)
        return "wrong merchant", 400

    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
        # 3. Замовлення має існувати, а сума й валюта — збігатися з тими, що ми створювали.
        if order is None:
            log_callback(False, "unknown order", order_id, data)
            return "unknown order", 404
        if abs(float(info.get("amount", -1)) - order["amount"]) > 0.001 or info.get("currency") != order["currency"]:
            log_callback(False, "amount mismatch", order_id, data)
            return "amount mismatch", 400

        st = info.get("status")
        if st in PAID_STATUSES:
            new = "paid"
        elif st in FAIL_STATUSES:
            new = "failed"
        else:
            new = "processing"                   # wait_secure, 3ds_verify, processing ...
        # 4. Ідемпотентність: оплачене замовлення вже не змінюємо повторним callback.
        if order["status"] != "paid":
            con.execute("UPDATE orders SET status=?, liqpay_status=?, payment_id=?, updated_at=? WHERE order_id=?",
                        (new, st, str(info.get("payment_id", "")), now(), order_id))
    log_callback(True, f"ok: {st}", order_id, data)
    return "ok", 200


@app.route("/result/<order_id>", methods=["GET", "POST"])
def result(order_id):
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
    if order is None:
        abort(404)
    return render_template("result.html", order=order)


@app.get("/api/status/<order_id>")
def api_status(order_id):
    with db() as con:
        order = con.execute("SELECT status, amount FROM orders WHERE order_id=?", (order_id,)).fetchone()
    if order is None:
        abort(404)
    return jsonify(dict(order))


@app.post("/api/recheck/<order_id>")
def recheck(order_id):
    """Резерв, якщо callback не дійшов: сервер сам питає LiqPay про статус (запит підписаний private_key)."""
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
    if order is None:
        abort(404)
    try:
        info = liqpay.status(order_id)
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    st = info.get("status")
    if st in PAID_STATUSES and abs(float(info.get("amount", -1)) - order["amount"]) < 0.001:
        with db() as con:
            con.execute("UPDATE orders SET status='paid', liqpay_status=?, payment_id=?, updated_at=? WHERE order_id=?",
                        (st, str(info.get("payment_id", "")), now(), order_id))
    return redirect(url_for("result", order_id=order_id))


@app.get("/admin")
def admin():
    """Журнал для демонстрації: замовлення та всі отримані callback (і відхилені теж)."""
    # Тільки локально: запити через тунель ngrok мають заголовок X-Forwarded-For.
    if request.remote_addr not in ("127.0.0.1", "::1") or request.headers.get("X-Forwarded-For"):
        abort(403)
    with db() as con:
        orders = con.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 50").fetchall()
        cbs = con.execute("SELECT * FROM callbacks ORDER BY id DESC LIMIT 50").fetchall()
    return render_template("admin.html", orders=orders, callbacks=cbs)


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
