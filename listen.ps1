# Пересилає webhook-події Stripe (тестовий режим) на локальний сервер. Ключ береться з .env.
$key = (Select-String -Path "$PSScriptRoot\.env" -Pattern '^STRIPE_SECRET_KEY=(.*)').Matches[0].Groups[1].Value
stripe listen --api-key $key --forward-to localhost:5000/webhook `
    --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.async_payment_failed,checkout.session.expired
