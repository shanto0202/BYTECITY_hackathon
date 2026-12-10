"""Person A: replay Night 0 through the real HTTP app (checks the engine <-> app seam)."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from fastapi.testclient import TestClient
from app.main import create_app

d = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'docs', 'Night_Watch_Night_0.json'), encoding='utf-8'))
c = TestClient(create_app())
ok = True
for x in d['deliveries']:   # file order = grader order (ooo wave already ordered 4 then 3)
    r = c.post('/decide', json=x['event'])
    exp = x['body']
    got = r.json()
    bad = r.status_code != x['status'] or any(got.get(k) != exp.get(k) for k in ('decision', 'reason_codes', 'matched_rules', 'actions', 'balance_after', 'facts'))
    print(x['event']['seq'], r.status_code, 'MISMATCH' if bad else 'ok')
    if bad:
        ok = False; print('  got', got); print('  exp', exp)
print('INTEGRATION OK' if ok else 'INTEGRATION FAIL')
