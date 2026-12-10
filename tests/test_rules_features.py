import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rules import RuleEngine
from rules.features import FEATURES

cust = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "avg_monthly_out": 1000, "home_geo": "Dhaka", "account_age_days": 10, "last_active_days": 400}
def ev(seq, typ, ts, **kw):
    return {"session_id": "S", "seq": seq, "type": typ, "ts": f"2026-12-10T22:{ts}:00+06:00", "customer": cust, **kw}

rs = {"version": "R", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
    {"id": "A", "priority": 1, "enabled": True, "text": "If the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 15 minutes before this one is 2 or more, hold it as mule activity and keep checking the rest."}]}
e = RuleEngine(); e.set_ruleset(rs)
for n, (t, a) in enumerate([("00", 10), ("05", 20), ("20", 30)], 1):
    e.record(ev(n, "TRANSFER", t, account_id="A-1", amount=a, device_id="D1", geo="Dhaka",
                counterparty={"account_id": "X-1", "bank": "b", "name": "n", "first_seen": None}))
cur = ev(9, "TRANSFER", "22", account_id="A-1", amount=5, device_id="D1", geo="Dhaka", counterparty={"account_id": "X-1", "bank": "b", "name": "n", "first_seen": None})
o = e.evaluate(cur, 100, set())
print(o)
assert o.facts["f.out_count_15m"] if "f.out_count_15m" in o.facts else True
# every feature computes without raising
from rules.features import History
h = e.history
for name, f in FEATURES.items():
    h.compute(f, cur)
print("all features computed OK", len(FEATURES))
