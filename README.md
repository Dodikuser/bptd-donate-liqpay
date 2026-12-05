# Донат на ЗСУ через Stripe (тестовий режим)

Практична робота з дисципліни «Безпека програм та даних», завдання 3.

Flask-сервер, який:

1. показує сторінку донату і створює замовлення в SQLite;
2. ініціює платіж зі свого коду: секретним ключем `sk_test_...` створює **Stripe Checkout Session** (`POST /v1/checkout/sessions`) і переадресовує браузер на сторінку оплати Stripe;
3. приймає **webhook** від Stripe (`POST /webhook`) і **перевіряє підпис** із заголовка `Stripe-Signature`:
   `v1 = HMAC-SHA256(whsec, "t.тіло")`, порівняння за сталий час, вікно свіжості 300 с (захист від replay);
4. звіряє `order_id`, id сесії, суму й валюту з тим, що записано в БД;
5. показує «Дякуємо!» тільки тоді, коли замовлення отримало статус `paid` після перевіреного webhook.

## Запуск

```powershell
pip install -r requirements.txt
copy .env.example .env                                # вписати sk_test_... з dashboard.stripe.com (Test mode)
stripe listen --print-secret --api-key sk_test_...    # виведе whsec_... -> вписати в STRIPE_WEBHOOK_SECRET
python app.py                                         # вікно 1: сервер
powershell -ExecutionPolicy Bypass -File .\listen.ps1  # вікно 2: Stripe CLI пересилає події на /webhook
```

Відкрити `http://127.0.0.1:5000`, обрати суму (від 50 ₴) і оплатити тестовою карткою Stripe
`4242 4242 4242 4242` (будь-який термін у майбутньому, будь-який CVC).

- `/admin` — журнал замовлень і всіх webhook, зокрема відхилених (працює тільки локально).
- `python test_webhook.py` — надсилає подію без підпису, з підробленим підписом, зі зміненим тілом,
  зі старою міткою часу, з неправильною сумою, а потім справжню. Проходить тільки справжня.
- `python test_signature.py` — звіряє наш підпис з офіційною бібліотекою `stripe`.

## Структура

| Файл | Призначення |
|---|---|
| `app.py` | маршрути: `/`, `/create`, `/webhook`, `/result/<id>`, `/api/status/<id>`, `/api/recheck/<id>`, `/admin` |
| `stripe_client.py` | запити до Stripe API без SDK, перевірка підпису webhook |
| `templates/`, `static/` | сторінки донату, результату, помилки та журналу |
| `test_webhook.py` | перевірка захисту від підробленого webhook |
| `test_signature.py` | звірка алгоритму підпису з офіційною бібліотекою |

Секретні ключі зберігаються лише в `.env`, а цей файл виключено з репозиторію через `.gitignore`.
