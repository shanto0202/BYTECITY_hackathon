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
python -m pytest -q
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

The [hosted smoke check](https://github.com/shanto0202/BYTECITY_hackathon/actions/workflows/night-watch-health.yml) checks `/health` throughout the evaluation window, ending at 10 pm Bangladesh time on 12 December 2026. Render's free tier can spin down after 15 minutes without inbound traffic, and GitHub's scheduled runs can be delayed. A process restart or idle shutdown clears active sessions. [Render free tier](https://render.com/docs/free) · [GitHub scheduled workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Event processing and assumptions

- Validation checks the JSON object, then envelope and event-specific fields. For a known session, buffered and processed sequences are checked before account membership. Invalid input does not enter the queue. Required null fields are missing, except `counterparty.first_seen`, which requires the key and accepts null. `memo` is optional and nullable. Password-reset `method` accepts any string.
- The request timestamps are real whole-second Bangladesh times. `received_at` cannot precede `ts`. Money events must name the configured customer who owns the account, and INTERNAL transfers must name a separate configured account. Future and unprocessed verdict references are valid and have no effect.
- Each session has its own sequencer and engine. One drain task per session serializes ledger changes and rule history. For a gap it uses the arrival time of the oldest waiting delivery and the configured timeout, capped at six seconds. Expired slots before the next buffered sequence are skipped together. Duplicate requests share the original result. Comparisons include every supplied field, including `received_at`, and ignore JSON object key order. A completed session still serves stored replies.
- Available balance reflects debits, reserves, and credits. A legitimate verdict captures an existing reserve and credits an INTERNAL recipient, while a fraud verdict releases the reserve. A fraud verdict on any processed transfer adds the payee to the session's confirmed-fraud set. Only final holds use analyst capacity, indexed by the transaction's local date and hour.
- The compiler owns rule text and feature history. A compilation failure takes its sequence's turn and its HTTP 422 replays on duplicates. Every valid processed event reaches engine history once, after its decision is final.
