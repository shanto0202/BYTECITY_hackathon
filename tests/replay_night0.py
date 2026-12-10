"""Replay the official Night 0 fixture through the ASGI app or a public URL."""

import argparse
import asyncio
import itertools
import json
from collections import defaultdict, deque
from pathlib import Path
import sys
from uuid import uuid4

import httpx


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "docs/Night_Watch_Night_0.json"


async def ordered_wave(client, deliveries, order, delay, prefix):
    by_seq = defaultdict(deque)
    for delivery in deliveries:
        by_seq[delivery["event"]["seq"]].append(delivery)

    wave = [by_seq[seq].popleft() for seq in order] if order else list(deliveries)

    async def send(delivery, index):
        if delay and index:
            await asyncio.sleep(delay * index)
        event = delivery["event"]
        if prefix:
            event = {**event, "session_id": prefix + event["session_id"]}
        response = await client.post("/decide", json=event)
        return delivery, response

    return await asyncio.gather(*(send(delivery, index) for index, delivery in enumerate(wave)))


def compare(delivery, response, ignore_facts):
    problems = []
    if response.status_code != delivery["status"]:
        problems.append(f"status: expected {delivery['status']}, got {response.status_code}")
    try:
        body = response.json()
    except ValueError:
        return [*problems, f"expected a JSON body, got {response.text[:200]!r}"]
    if not isinstance(body, dict):
        return [*problems, f"expected an object, got {body!r}"]

    expected = delivery["body"]
    ignored = {"explanation"}
    if ignore_facts:
        ignored.add("facts")
    for field in sorted((expected.keys() | body.keys()) - ignored):
        if field not in body:
            problems.append(f"{field}: missing, expected {expected[field]!r}")
        elif field not in expected:
            problems.append(f"{field}: unexpected value {body[field]!r}")
        elif json.dumps(body[field], sort_keys=True) != json.dumps(expected[field], sort_keys=True):
            problems.append(f"{field}: expected {expected[field]!r}, got {body[field]!r}")
    return problems


async def replay(base_url, ignore_facts, literal_session):
    data = json.loads(FIXTURE.read_text())
    prefix = f"replay-{uuid4().hex}-" if base_url and not literal_session else ""
    transport = None
    if not base_url:
        sys.path.insert(0, str(ROOT))
        from app.main import create_app

        transport = httpx.ASGITransport(app=create_app())
        base_url = "http://night-watch"
    failures = 0
    async with httpx.AsyncClient(base_url=base_url, transport=transport, timeout=8) as client:
        health = await client.get("/health", timeout=90)
        if health.status_code != 200 or health.json() != {"status": "ok"}:
            raise SystemExit(f"/health did not report ready: {health.status_code} {health.text}")

        for (kind, block), group in itertools.groupby(
            data["deliveries"], key=lambda entry: (entry["wave"], entry.get("block"))
        ):
            deliveries = list(group)
            if kind == "seq":
                for delivery in deliveries:
                    result = await ordered_wave(client, [delivery], None, 0, prefix)
                    failures += report(result, ignore_facts)
                continue
            wave = data["waves"][block]
            delay = 0.05 if kind == "ooo" else 0
            result = await ordered_wave(client, deliveries, wave.get("order"), delay, prefix)
            failures += report(result, ignore_facts)

    total = len(data["deliveries"])
    print(f"{total - failures}/{total} deliveries matched.")
    return failures != 0


def report(result, ignore_facts):
    failures = 0
    for delivery, response in result:
        event = delivery["event"]
        problems = compare(delivery, response, ignore_facts)
        print(f"{'FAIL' if problems else 'PASS'} seq {event['seq']} {event['type']}")
        for problem in problems:
            print(f"  {problem}")
        failures += bool(problems)
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="public base URL (default: run in-process)")
    parser.add_argument("--ignore-facts", action="store_true", help="skip the facts field")
    parser.add_argument("--literal-session", action="store_true", help="send the fixture session ID unchanged")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(replay(args.url, args.ignore_facts, args.literal_session)))
