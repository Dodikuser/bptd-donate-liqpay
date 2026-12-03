"""Перевірка, що підпис рахується так само, як у документації LiqPay (приклад зі сторінки Checkout)."""
from liqpay import LiqPay

PRIVATE = "a4825234f4bae72a0be04eafe9e8e2bada209255"
DATA = ("eyJwdWJsaWNfa2V5IjoiaTAwMDAwMDAwIiwidmVyc2lvbiI6NywiYWN0aW9uIjoicGF5IiwiYW1vdW50IjoiMyIsImN1cnJlbmN5Ijoi"
        "VUFIIiwiZGVzY3JpcHRpb24iOiJ0ZXN0Iiwib3JkZXJfaWQiOiIwMDAwMDEifQ==")
EXPECTED = "0adgJ8F2Ds5HCVkcz4AlmdLMRoIJf7IxsL3QmeFRz/s="

lp = LiqPay("i00000000", PRIVATE)
assert lp.sign(DATA) == EXPECTED, lp.sign(DATA)
assert lp.verify(DATA, EXPECTED) and not lp.verify(DATA, "AAAA" + EXPECTED[4:])
print("OK: підпис збігається з прикладом документації LiqPay:", EXPECTED)
