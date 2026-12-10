# Night Watch

Night Watch is the Byte City Bank decision service for RUET CSE Fest 2K27. It exposes `GET /health` and `POST /decide`.

The [public Render service](https://bytecity-night-watch-4u7q.onrender.com/health) runs one Docker instance with one Uvicorn worker. Session state lives in memory for that worker's lifetime.

## Run and verify

From the repository root with Python 3.11 or newer:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

In another terminal with the virtual environment activated:

```sh
pytest -q
python tests/replay_night0.py
python tests/replay_night0.py --url https://bytecity-night-watch-4u7q.onrender.com
```

The replay follows the fixture's wave ordering, checks status and response fields including `facts`, and ignores `explanation` as specified by the grader. Remote replays use a fresh session ID each time. Pass `--literal-session` to send the fixture ID unchanged or `--ignore-facts` when testing a stub engine.

## Deploy

```sh
docker build -t night-watch .
docker run --rm -p 8000:8000 -e PORT=8000 night-watch
```

Create a Render Docker web service from the repo using `render.yaml` or equivalent settings. Keep one instance and one worker. The Docker command honors `PORT`, and Render checks `/health`. Automatic deploys are disabled so a verified revision stays pinned. If releasing another commit, deploy it explicitly and rerun Night 0 against the public URL before submissions lock.

The cron-job.org job **Night Watch Render health** sends an unauthenticated GET to the public `/health` endpoint every five minutes. It uses the `Asia/Dhaka` time zone, expires on 12 December 2026 at 10 pm, and saves responses in the job history. A Render restart clears active sessions. [cron-job.org console](https://console.cron-job.org/jobs) · [Render free tier](https://render.com/docs/free)

## Event processing

- Each session has its own sequencer, ledger, and engine. One drain task per session serializes ledger changes and rule history. Rule and ledger work runs in a thread to keep other sessions responsive.
- Money events apply incoming credit, the frozen-account check, the available-balance check, rules, hourly hold capacity, freeze, and the final ledger effect in that order. Hold capacity is keyed by the Dhaka date and hour in `ts` and counts final holds.
- Available balance reflects debits, reserves, and credits. A legitimate verdict captures an existing reserve and credits an INTERNAL recipient, while a fraud verdict releases the reserve. A fraud verdict on any processed transfer adds the payee to the session's confirmed-fraud set. Only final holds use analyst capacity, indexed by the transaction's local date and hour.
- A compilation failure takes its sequence's turn and its HTTP 422 replays on duplicates. Every valid event processed by the bank is recorded once after its decision is final. If bank processing unexpectedly raises, the sequencer stores HTTP 503 `PROCESSING_FAILED` at that sequence and continues.

## Assumptions

- Validation checks JSON syntax and object type, then the envelope in this order: `session_id`, `seq`, `type`, `ts`, `received_at`. It then checks that the event type is known and `received_at` is at or after `ts`, followed by required and typed event fields, declared nested blocks, and START configuration and accounts. Session existence comes next, followed by duplicate or mismatch checks, stale or closed sequence checks, account membership, then account ownership and the requirement for a distinct INTERNAL recipient. Within each schema, the first failing field determines the response. HTTP 400 never queues an event or advances a sequence.
- Required null fields count as missing. The `counterparty.first_seen` key is required and nullable, `memo` is optional and nullable, and password-reset `method` accepts any string. Timestamps must be real whole-second Dhaka times. Sequence numbers govern processing order. Rulesets arrive as objects and the rule engine handles compilation.
- Payload identity compares the full decoded JSON object, including `received_at` and extra fields, with object keys sorted. A pending duplicate shares the original result. A completed session serves stored replies and returns `STALE_SEQ` for a new sequence.
- For a missing sequence, the timer starts from the arrival of the oldest waiting delivery. The wait is `min(gap_timeout_ms / 1000, 6.0)` seconds. At expiry the sequencer skips all missing sequence numbers before the lowest buffered delivery, then continues processing. A skipped sequence returns HTTP 409 `STALE_SEQ`. The HTTP budget is 6.75 seconds, with a 6.5-second processing deadline checked before queued work and before applying a money-out rule result. Requests that hit the HTTP deadline return HTTP 503.
- Future, skipped, or unknown verdict references get an ACK and have no effect. A verdict on a transfer with no open hold has no ledger effect. A FRAUD verdict can still mark its payee.
