# MASTER PROMPT FOR CODEX (Person B) — paste everything below the line

---

You are Person B on a two-person team building a hackathon submission called **Night Watch** (RUET CSE Fest 2K27 AI Hackathon, Mission 01). **Hard deadline: submissions lock at 10:00 PM Bangladesh time on 10 Dec 2026 — work fast, ship a working, deployed service first, polish later.** A teammate (Person A, an AI pair) is working in parallel on the rule engine. You own everything else. You two must never edit the same files.

## 0. Read these first (in this order, fully)
1. `CONTRACT.md` — the split of work and the FROZEN interface between us. Obey it literally.
2. `docs/problem_statement.txt` — official problem statement (text extracted from the PDF in `docs/`). Sections 5–12 are your bible: API contract, HTTP behaviour, how a night is run, request schema, response schema, error codes, bank mechanics (pipeline, holds, verdicts, freeze), scoring.
3. `docs/rule_language.txt` — official rule language + keyword table. Mostly Person A's area, but read §1.4–1.8 so you understand what `facts`/`matched_rules`/422 mean. (Note: the text extraction misaligns table columns; the PDF in `docs/` is the ground truth if you doubt something.)
4. `docs/Night_Watch_Night_0.json` — a practice night: every delivery in the order the grader sends it, with the exact expected status and body. It is your first end-to-end test.

## 1. What we are building
One HTTP service (Python 3.11+, FastAPI + uvicorn recommended) with `GET /health` → `{"status":"ok"}` and `POST /decide`. A grader streams events of many simulated banking nights (one `session_id` = one night) to `/decide`; for every event we must return exactly one correct JSON response synchronously. It is graded field-by-field on hidden nights: facts, rule engine, concurrency, out-of-order handling, Taka saved, ledger, idempotency, validation, isolation. Everything deterministic: same night → same answers.

## 2. YOUR SCOPE (everything inside `app/`, plus top-level project files and tests prefixed as below)
Create `app/` (package, `app/main.py` exposing `app`), `requirements.txt`, `Dockerfile`, `README.md`, deploy config, and `tests/test_app_*.py`, `tests/replay_night0.py`. **Do NOT create or edit anything inside `rules/`** — that is Person A's. A stub `rules/engine.py` already exists so you can integrate immediately; it returns the ruleset's default decision. Real logic will be dropped in without changing its public API.

### 2.1 Endpoints & HTTP behaviour (Problem Statement §5, §8)
* `GET /health` → 200 `{"status":"ok"}`.
* `POST /decide`: always JSON. Valid → HTTP 200 with the response body of §8. Errors → status + `{"error": CODE}` (§8.4): 400 `MALFORMED_JSON` / `MISSING_FIELD` / `INVALID_FIELD` / `UNKNOWN_TYPE` / `UNKNOWN_SESSION` / `UNKNOWN_ACCOUNT`, 409 `PAYLOAD_MISMATCH` / `STALE_SEQ`, 422 `COMPILATION_FAILED`.
* Never return a 500 or a non-JSON body: wrap everything in a catch-all that still returns a sensible JSON (a crash = failed checks, but a hung/dead server is worse). Every call must answer in < 8 s (target: < 2 s even for held-back events).
* Non-money events reply exactly `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}` (SESSION_START / RULES_UPDATE compile failure → 422 instead).

### 2.2 Validation (7 marks) — implement precisely from §7 and §8.4
Per-type required fields (table in §7.3), enum checks (`rail`, `segment`, `age_band`, `entry_mode`, `verdict`, `method`…), integer positive `amount` (booleans are NOT integers; floats like 100.5 or 100.0? treat non-int JSON numbers as invalid), timestamp format `YYYY-MM-DDTHH:MM:SS+06:00`, null-valued required field = `MISSING_FIELD`, wrong type/impossible value = `INVALID_FIELD`, unknown `type` = `UNKNOWN_TYPE`, session with no SESSION_START = `UNKNOWN_SESSION`, money event whose `account_id` (or INTERNAL `counterparty.account_id`) is not in `config.accounts` = `UNKNOWN_ACCOUNT`. Each invalid test event has exactly one problem. **An invalid (400) event changes no state, is not stored and does not take its seq's turn.** Think carefully about the check order when more than one could apply (e.g. unknown session vs missing field) and pick the most natural; document your choice in README.

### 2.3 Sessions, isolation, concurrency (Isolation 6 + Concurrency 12)
* State per `session_id` only (dict of sessions guarded properly). Nothing leaks between nights. Several nights run at the same time.
* Within a night, process events **strictly one at a time in seq order** (a single per-session lock / single consumer). In a "rush hour" ~30 requests hit the same account within milliseconds: with strict serialization the balance can never be overspent. Never use blocking sleeps on the event loop — use `asyncio` (futures/conditions) or per-session locks with threads, but make sure one slow/held request never blocks other sessions.

### 2.4 Out-of-order, gap timeout, duplicates (Out-of-order 12 + Idempotency 9)
Read §6 carefully. Facts: `seq=1` is always SESSION_START, sent alone, wait for its ACK. Events of a night may arrive out of order (an "ooo wave": staggered ≤ 100 ms apart), twice, late, or never. Required behaviour:
* Maintain `next_seq`. An event with `seq == next_seq` is processed now (then drain any buffered successors). An event with `seq > next_seq` is **buffered and its HTTP request is held open** until its turn comes and then answers with its own real response (this is the "hold back" the doc mentions; answer within 8 s).
* **Gap timeout**: `config.gap_timeout_ms` (e.g. 1500). If the missing `next_seq` has not arrived within that time after a later event started waiting, **give up the slot** (never wait forever): advance `next_seq` past the missing seq and process the buffered events. The given-up seq is simply absent from the history. A late copy of a dropped event arrives ≥ 4 s later → it must get `409 STALE_SEQ` (the night has already moved past its seq without it) and must change nothing. Choose the timer carefully (it should start when a gap is first observed / when the waiting event arrived, and a request must never exceed ~7 s in total).
* **Duplicates**: same seq + identical payload → return **exactly the stored response of the first time** (same status/body, even a 422, even if rules changed since); if the original is still waiting in the buffer, the duplicate waits for the same result. Same seq + different payload → `409 PAYLOAD_MISMATCH`. Compare payloads ignoring key order (canonical JSON; also ignore `received_at`? — NO: compare the full payload, but be tolerant: a true duplicate has the identical payload; only use received_at-insensitive comparison if the Night 0 file shows duplicates differing there — check and document).
* A seq lower than `next_seq` that you never processed (given up) → `409 STALE_SEQ`; one you did process with a different payload → `409 PAYLOAD_MISMATCH`.
* `SESSION_END` is `seq = N`; after it, keep the session readable for duplicates.

### 2.5 Ledger + pipeline (Ledger 10, Consequences 12) — §10 exactly
Per session keep: balances for each `config.accounts` entry (start = opening balance), open holds (`seq → {account, amount, counterparty, kind}`), per-hour hold counters keyed by **Dhaka hour of the event's `ts`**, the frozen-account set, the stored responses by seq, `confirmed_fraud_payees: set[str]`.
Implement §10.2 steps in order for every valid new money event:
1. `SALARY_CREDIT` / `REMITTANCE_IN`: credit amount (even into a frozen account); respond `APPROVE`, `["NONE"]`, `matched_rules: []`, `actions: []`, `balance_after`, optional `facts: {}`, `explanation`. No rules.
2. Account frozen → `DECLINE`, `["ACCOUNT_FROZEN"]`, `matched_rules: []`, `actions: []`.
3. available balance < amount → `DECLINE`, `["INSUFFICIENT_FUNDS"]`, `matched_rules: []`, `actions: []`.
4. Rule engine: `outcome = engine.evaluate(event, available_balance, set(confirmed_fraud_payees))`.
5. If decision is HOLD and this Dhaka-hour's analyst capacity (`config.hold_capacity_per_hour`) is exhausted → decision `APPROVE`, `reason_codes = ["HOLD_CAPACITY_EXCEEDED"]`, matched_rules unchanged. Only final HOLDs consume capacity; capacity never comes back (not even after a verdict).
6. If final decision is DECLINE and `outcome.freeze` → `actions=[{"type":"FREEZE","account_id":acct}]` and freeze the account (for the rest of the night; incoming money still credited). Else `actions=[]`.
7. Apply money effect: APPROVE debits; HOLD reserves (lowers available balance); DECLINE nothing. An approved INTERNAL transfer credits the receiving `counterparty.account_id` immediately; a held one credits only after an analyst `LEGIT`. Set `balance_after` = available balance of `account_id` after the event. Store the response under its seq.
Every money response includes `facts` (from outcome; `{}` for steps 1–3 responses), and an `explanation` string (not scored, make it faithful and short).
**ANALYST_VERDICT** (§10.4): references an earlier event by `ref_seq`. If your stored decision for that event was HOLD and the hold is still open: `FRAUD` → release the reserved amount back to the sender; `LEGIT` → capture (final debit) and, on an INTERNAL transfer, credit the receiving account. Every other case (not a hold, already resolved, never processed, given up, future, non-money) → no money effect. A FRAUD verdict on a **TRANSFER** (whatever your decision was, held or not) adds its `counterparty.account_id` to `confirmed_fraud_payees` forever (idempotent). Response is the plain ACK.
`RULES_UPDATE` → `engine.set_ruleset(event["rules"])`; `SESSION_START` → create the session state, `engine.set_ruleset(event["config"]["rules"])`. On `CompilationError` → `422 {"error":"COMPILATION_FAILED"}` (the event still takes its seq turn; its duplicate must also get the 422; `record()` it anyway).
After finalising each valid non-duplicate event (any type) in seq order call `engine.record(event)` — exactly as specified in `CONTRACT.md`.
Use integer math only. Taka amounts can exceed 32 bits.

### 2.6 Deployment + tests (do the deploy EARLY — by ~9:30 PM have a public URL working)
* `requirements.txt` (fastapi, uvicorn[standard]), `Dockerfile` (python:3.12-slim, `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}`, **single worker** so session state stays in one process), `README.md` (how to run/test/deploy, design decisions, check-order choices). Deploy to a free host with a public HTTPS URL that stays up until 12 Dec 10 PM (Render / Railway / Fly.io / HuggingFace Spaces docker …). Cold start ≤ 90 s is fine, but disable sleeping if possible.
* `tests/replay_night0.py`: replays `docs/Night_Watch_Night_0.json` against the app (in-process with `httpx`/TestClient, or against a URL), sending each delivery in file order with its wave behaviour (`ooo` wave order `[4, 3]` means seq 4 arrives before seq 3, staggered), and diffs status+body field by field (ignore `explanation`, and `facts` until Person A's engine is real). Expected on the real engine: all 7 deliveries match.
* Write your own tests for: ordering + gap timeout + STALE_SEQ, duplicate/idempotency, payload mismatch, every validation error, hold capacity per hour, frozen account, insufficient funds, concurrency burst (30 simultaneous debits on one account must never overdraw), session isolation, internal transfer crediting, analyst verdict flows.

## 3. Interface you must call (frozen — details in CONTRACT.md)
```python
from rules import RuleEngine, RuleOutcome, CompilationError
engine = RuleEngine()                       # per session
engine.set_ruleset(ruleset_dict)            # may raise CompilationError
outcome = engine.evaluate(event, available_balance, confirmed_fraud_payees)   # only money-out events, step 4
engine.record(event)                        # once per valid, processed, non-duplicate event, in seq order
# outcome: .decision .reason_codes .matched_rules .freeze .facts
```

## 4. Working rules
* Priority order: (1) correct core pipeline + HTTP contract + Night 0 passing, (2) deployed URL, (3) ordering/gap-timeout robustness, (4) validation completeness, (5) tests/README. Commit early and often to the shared GitHub repo, only touching your own files (`app/`, `tests/test_app_*.py`, `tests/replay_night0.py`, root config/docs). Do not touch `rules/` and `CONTRACT.md`.
* If a requirement is ambiguous, pick the most literal reading of the problem statement, write the choice in `README.md` under "Assumptions", and move on — do not stall.
* If you need a change in the interface, append it to `CONTRACT_CHANGES.md` (do not modify `CONTRACT.md`) and tell the human; keep working against the current contract meanwhile.
* The statement says it clearly: "Every rule is stated exactly once, in the place where the bank would naturally explain it" — re-read the relevant section whenever you are unsure rather than guessing.
* Report back, when done: what is implemented, what is not, how to run the tests, the deployed base URL, and every assumption you made.

Start now: read the docs, then scaffold `app/`, get `/health` + `/decide` working against the stub engine with Night 0, deploy, then harden.
