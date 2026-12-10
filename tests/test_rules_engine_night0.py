import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rules import RuleEngine

d = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'docs', 'Night_Watch_Night_0.json'), encoding='utf-8'))
evs = sorted((x for x in d['deliveries']), key=lambda x: x['event']['seq'])
eng = RuleEngine(); bal = {}; ok = True
for x in evs:
    e = x['event']; t = e['type']
    if t == 'SESSION_START':
        eng.set_ruleset(e['config']['rules']); bal = {a['account_id']: a['balance'] for a in e['config']['accounts']}
    elif t == 'RULES_UPDATE':
        eng.set_ruleset(e['rules'])
    elif t == 'TRANSFER':
        o = eng.evaluate(e, bal[e['account_id']], set())
        exp = x['body']
        got = dict(decision=o.decision, reason_codes=o.reason_codes, matched_rules=o.matched_rules, facts=o.facts)
        for k in got:
            if got[k] != exp[k]:
                ok = False; print('MISMATCH', k, got[k], exp[k])
        print(got)
    eng.record(e)
print('NIGHT0 OK' if ok else 'NIGHT0 FAIL')
