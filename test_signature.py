"""Звірка нашої реалізації підпису webhook з офіційною бібліотекою Stripe (pip install stripe)."""
import json
import time

import stripe

from stripe_client import Stripe

WHSEC = "whsec_crosscheck_example"
ours = Stripe("sk_test_example", WHSEC)
body = json.dumps({"id": "evt_1", "object": "event", "type": "checkout.session.completed"}).encode()
t = int(time.time())

stripe.Webhook.construct_event(body.decode(), f"t={t},v1={ours.sign(body, t)}", WHSEC)  # кидає виняток, якщо підпис хибний
print("1) офіційна бібліотека приймає наш підпис: OK")
official = stripe.WebhookSignature._compute_signature(f"{t}.{body.decode()}", WHSEC)
ours.verify_webhook(body, f"t={t},v1={official}")
print("2) наш сервер приймає підпис офіційної бібліотеки: OK")
