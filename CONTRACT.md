# Night Watch — Work split & interface contract (READ FIRST)

Deadline: submissions lock **10 Dec 2026, 10:00 PM BST**. Two people work in parallel, **zero shared files**.
Language: **Python 3.11+**. Source of truth for behaviour: `docs/problem_statement.txt` and `docs/rule_language.txt`
(text extracted from the official PDFs in `docs/`). Practice night: `docs/Night_Watch_Night_0.json`.

```
nightwatch/
  docs/            official files (read-only)
  CONTRACT.md      this file (read-only after sharing)
  rules/           PERSON A (Claude)  — rule engine. stdlib only. Person B NEVER edits this folder.
  app/             PERSON B (Codex)   — HTTP service, sessions, ordering, validation, ledger, pipeline, deploy.
  tests/
    test_rules_*.py   Person A
    test_app_*.py, replay_night0.py   Person B
  requirements.txt, Dockerfile, README.md, render.yaml/Procfile ...   Person B
```

## Person A — `rules/` (rule engine)
* Parse the English `text` of every rule into the exact compiled rule (Rule Language §1, §1.7, keyword table §2).
* Evaluate rules (priority order, stop flags, combination of matched rules -> decision/reasons/freeze).
* Maintain per-night event **history** and compute every built-in fact and every `f.*` feature of the keyword table.
* Return the `facts` dict for the response.

## Person B — `app/` (everything else)
* `GET /health`, `POST /decide` (FastAPI + uvicorn recommended; any stack is fine).
* Request validation and all 400/409/422 error responses (Problem Statement §8.4).
* Per-session state; session isolation; concurrency safety (many nights at once, bursts of ~30 requests).
* Reorder buffer: out-of-order delivery, gap timeout, giving up a missing seq, late copies -> `409 STALE_SEQ`.
* Idempotency: duplicate seq same payload -> exact stored response; different payload -> `409 PAYLOAD_MISMATCH`.
* Ledger: balances, holds, hold capacity per Dhaka hour, freezes, internal-transfer credits, analyst verdicts,
  confirmed-fraud payees, `balance_after`, `explanation`.
* The decision pipeline (Problem Statement §10.2 steps 1-7) — it CALLS the rule engine at step 4.
* Deployment (Dockerfile + free host, public HTTPS URL), README, Night-0 replay test harness, load/concurrency tests.

## The ONLY interface between the two parts (frozen)

```python
from rules import RuleEngine, RuleOutcome, CompilationError

engine = RuleEngine()                      # one per session; create at SESSION_START
engine.set_ruleset(ruleset_dict)           # SESSION_START.config.rules or RULES_UPDATE.rules  (the raw JSON dict)
outcome = engine.evaluate(event, available_balance, confirmed_fraud_payees)   # pipeline step 4
engine.record(event)                       # add to the night's history
```

### `set_ruleset(ruleset: dict) -> None`
* Compiles the English. Replaces the live ruleset **only on success**.
* Raises `CompilationError` -> Person B answers `422 {"error":"COMPILATION_FAILED"}` (the event still consumes its seq,
  a duplicate gets the same 422). Person A's compiler is best-effort and almost never raises (the expected answer is
  always the plain ACK, so raising is the worst outcome), but Person B must handle the exception anyway.
* If it raises on the very first call (SESSION_START) the engine is left holding only the ruleset's `default`
  and no rules (this is the behaviour required by Rule Language §1.8) — nothing for Person B to do.
* Person B must NOT inspect rule text.

### `evaluate(event, available_balance, confirmed_fraud_payees) -> RuleOutcome`
* Call **only** for a money-out event (`TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`) that has already passed
  pipeline steps 2 (frozen) and 3 (funds) — i.e. step 4.
* `event`: the raw request JSON dict exactly as received (ts strings etc.). Do not mutate it.
* `available_balance`: int, the account's available balance **just before** this event (after earlier debits/holds/credits).
* `confirmed_fraud_payees`: `set[str]` of payee account ids (`counterparty.account_id`) on which an analyst has
  already given a FRAUD verdict on a TRANSFER (Problem Statement §10.4). Person B owns and updates this set.
* `evaluate` does **not** record the event and has no side effects.
* Returns `RuleOutcome`:
  * `decision`: `"APPROVE" | "HOLD" | "DECLINE"` — the rule engine's decision, BEFORE pipeline step 5 (hold capacity).
  * `reason_codes: list[str]`, `matched_rules: list[str]` — put straight into the response (unless step 5 overrides
    reason_codes with `["HOLD_CAPACITY_EXCEEDED"]`; `matched_rules` never changes).
  * `freeze: bool` — True iff final decision is DECLINE **and** a matched DECLINE rule has `freeze:true`.
    If True (and decision stays DECLINE): response `actions=[{"type":"FREEZE","account_id":<event.account_id>}]`
    and mark the account frozen. (Step 5 only touches HOLD, so DECLINE is never changed by it.)
  * `facts: dict` — put straight into the response `"facts"` field.

### `record(event) -> None`
* Call **exactly once** for **every valid, non-duplicate event that was processed, in seq order**, AFTER its decision
  is final — all event types: money events (whatever their decision, including declines from step 2/3, holds,
  and credits `SALARY_CREDIT` / `REMITTANCE_IN`), `LOGIN`, `SIM_SWAP`, `DEVICE_CHANGE`, `PASSWORD_RESET`,
  `BENEFICIARY_ADD`, `ANALYST_VERDICT`, `RULES_UPDATE`, `SESSION_START/END` (harmless).
* Do NOT call it for: invalid events (400), duplicates, events that were given up/never processed, stale (409) events.
* Because Person B delivers events to the engine in strict seq order (after the reorder buffer), history is always in order.

### Ownership of state (who computes what)
| Thing | Owner |
|---|---|
| event history, windows, all `f.*` features, built-in facts (`txn.hour`, `counterparty.*`, `txn.amount_pct_of_monthly_avg`, ...) | A |
| `account.balance` value | B passes `available_balance`; A just exposes it as the fact |
| `counterparty.confirmed_fraud` | B passes the set; A reads it |
| balances, holds, capacity, freeze status, verdict effects | B |

## Rules of collaboration
1. Never edit the other person's folder. If you need an interface change, write it in `CONTRACT_CHANGES.md` (append only)
   and tell the other person; do not just change code.
2. Person B can develop against the **stub** `rules/engine.py` (returns the ruleset default). Person A overwrites
   internals but never changes the public API above.
3. Everything must run with `pip install -r requirements.txt` + `uvicorn app.main:app` from the repo root
   (`rules/` and `app/` are sibling packages; run from `nightwatch/`).
