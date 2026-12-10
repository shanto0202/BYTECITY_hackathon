import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import sys
from threading import Event

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import bank, main
from app.main import create_app
from rules import CompilationError, RuleOutcome


START = datetime.fromisoformat("2026-12-10T22:30:00+06:00")
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def event(seq, kind, session="test", *, ts=None, **fields):
    time = ts or (START + timedelta(seconds=seq)).isoformat()
    return {"session_id": session, "seq": seq, "type": kind, "ts": time,
            "received_at": time, **fields}


def ruleset(decision="APPROVE", *, version="test", rules=()):
    return {"version": version, "default": {"decision": decision, "reason": "NONE"},
            "rules": list(rules)}


def start(session="test", *, balance=100, capacity=1, gap_ms=100, rules=None):
    return event(1, "SESSION_START", session, config={
        "night_start": START.isoformat(),
        "night_end": (START + timedelta(hours=6)).isoformat(),
        "hold_capacity_per_hour": capacity,
        "gap_timeout_ms": gap_ms,
        "accounts": [
            {"account_id": "A-1", "customer_id": "C-1", "balance": balance},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 0},
        ],
        "rules": rules if rules is not None else ruleset(),
    })


def customer(account):
    return {"id": account.replace("A-", "C-", 1), "segment": "SALARIED", "age_band": "26-35",
            "account_age_days": 30, "last_active_days": 1, "avg_monthly_out": 1500,
            "home_geo": "Dhaka"}


def transfer(seq, amount=10, *, sender="A-1", payee="X-1", session="test", ts=None, memo=None):
    return event(seq, "TRANSFER", session, ts=ts, account_id=sender, customer=customer(sender),
                 amount=amount, device_id="D-1", geo="Dhaka", memo=memo,
                 rail="INTERNAL" if payee.startswith("A-") else "NPSB",
                 counterparty={"account_id": payee, "bank": "Bank", "name": "Payee", "first_seen": None})


def salary(seq, amount=10, account="A-1", **kwargs):
    return event(seq, "SALARY_CREDIT", account_id=account, customer=customer(account),
                 amount=amount, source="Company", **kwargs)


def verdict(seq, ref, value, **kwargs):
    return event(seq, "ANALYST_VERDICT", ref_seq=ref, verdict=value, **kwargs)


def run(scenario):
    async def use_client():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await scenario(client)

    asyncio.run(use_client())


async def send(client, payload, status=200):
    response = await client.post("/decide", json=payload)
    assert response.status_code == status, response.text
    return response.json()


def test_out_of_order_replay_pending_duplicate_and_gap():
    async def scenario(client):
        assert await send(client, start(gap_ms=160)) == ACK
        future = asyncio.create_task(send(client, transfer(3)))
        await asyncio.sleep(0.03)
        duplicate = asyncio.create_task(send(client, transfer(3)))
        await asyncio.sleep(0.03)
        assert not future.done() and not duplicate.done()
        assert await send(client, transfer(3, 9), 409) == {"error": "PAYLOAD_MISMATCH"}
        assert (await send(client, salary(2, 50)))["balance_after"] == 150
        first, repeated = await asyncio.gather(future, duplicate)
        assert first == repeated
        assert first["balance_after"] == 140

        started = asyncio.get_running_loop().time()
        result = await send(client, transfer(6, 40))
        elapsed = asyncio.get_running_loop().time() - started
        assert 0.14 <= elapsed < 1.2
        assert result["balance_after"] == 100
        for seq in (4, 5):
            assert await send(client, transfer(seq), 409) == {"error": "STALE_SEQ"}

        assert await send(client, event(7, "SESSION_END")) == ACK
        reordered = dict(reversed(list(transfer(3).items())))
        assert await send(client, reordered) == first
        changed_time = {**transfer(3), "received_at": "2026-12-10T22:30:04+06:00"}
        assert await send(client, changed_time, 409) == {"error": "PAYLOAD_MISMATCH"}

    run(scenario)


def test_invalid_gap_filler_leaves_the_slot_missing():
    async def scenario(client):
        await send(client, start(gap_ms=160))
        future = asyncio.create_task(send(client, transfer(3)))
        await asyncio.sleep(0.03)
        assert await send(client, transfer(2, 0), 400) == {"error": "INVALID_FIELD"}
        assert not future.done()
        assert (await asyncio.wait_for(future, timeout=1))["balance_after"] == 90
        assert await send(client, transfer(2), 409) == {"error": "STALE_SEQ"}

    run(scenario)


def test_concurrent_burst_and_session_isolation():
    async def scenario(client):
        await asyncio.gather(send(client, start(balance=100)), send(client, start("other", balance=30)))
        early = asyncio.create_task(send(client, transfer(3)))
        await asyncio.sleep(0.02)
        assert (await send(client, transfer(2, 20, session="other")))["balance_after"] == 10
        assert not early.done()
        assert (await send(client, transfer(2)))["balance_after"] == 90
        assert (await early)["balance_after"] == 80

        replies = await asyncio.gather(*(send(client, transfer(i, 8)) for i in range(33, 3, -1)))
        replies.reverse()
        assert [body["decision"] for body in replies] == ["APPROVE"] * 10 + ["DECLINE"] * 20
        assert [body["balance_after"] for body in replies] == list(range(72, -1, -8)) + [0] * 20
        assert all(body["reason_codes"] == ["INSUFFICIENT_FUNDS"] for body in replies[10:])
        assert (await send(client, transfer(3, 10, session="other")))["balance_after"] == 0

    run(scenario)


INVALID_TRANSFERS = [
    ({"type": "CASH"}, "UNKNOWN_TYPE"),
    ({"type": False}, "INVALID_FIELD"),
    ({"amount": None}, "MISSING_FIELD"),
    ({"amount": -10}, "INVALID_FIELD"),
    ({"amount": 0}, "INVALID_FIELD"),
    ({"amount": False}, "INVALID_FIELD"),
    ({"amount": 10.0}, "INVALID_FIELD"),
    ({"amount": 10.5}, "INVALID_FIELD"),
    ({"rail": "LVTS"}, "INVALID_FIELD"),
    ({"ts": "2026-02-30T22:31:00+06:00"}, "INVALID_FIELD"),
    ({"ts": "2026-12-10T22:30:00Z"}, "INVALID_FIELD"),
    ({"received_at": "2026-12-10T22:30:01+06:00"}, "INVALID_FIELD"),
    ({"account_id": "A-9"}, "UNKNOWN_ACCOUNT"),
    ({"rail": "INTERNAL"}, "UNKNOWN_ACCOUNT"),
    ({"session_id": "unknown"}, "UNKNOWN_SESSION"),
    ({"customer": {**customer("A-1"), "segment": "RETIRED"}}, "INVALID_FIELD"),
    ({"customer": {**customer("A-1"), "age_band": "45-60"}}, "INVALID_FIELD"),
    ({"counterparty": {"account_id": "X-1", "bank": "Bank", "name": "Payee"}}, "MISSING_FIELD"),
    ({"counterparty": {"account_id": "X-1", "bank": "Bank", "name": "Payee", "first_seen": 3}},
     "INVALID_FIELD"),
]


@pytest.mark.parametrize("changes, code", INVALID_TRANSFERS)
def test_invalid_transfer_does_not_take_sequence(changes, code):
    async def scenario(client):
        assert await send(client, start()) == ACK
        assert await send(client, {**transfer(2), **changes}, 400) == {"error": code}
        assert (await send(client, transfer(2)))["balance_after"] == 90

    run(scenario)


@pytest.mark.parametrize("raw", [b"{", b"[]", b"null", b'{"amount":NaN}', b"\xff"])
def test_malformed_json(raw):
    async def scenario(client):
        response = await client.post("/decide", content=raw)
        assert response.status_code == 400
        assert response.json() == {"error": "MALFORMED_JSON"}

    run(scenario)


def test_other_types_and_optional_fields():
    async def scenario(client):
        await send(client, start())
        reset = event(2, "PASSWORD_RESET", customer=customer("A-1"), device_id="D-1", method="OTHER")
        assert await send(client, {**reset, "method": None}, 400) == {"error": "MISSING_FIELD"}
        assert await send(client, reset) == ACK
        card = event(3, "CARD_TXN", customer=customer("A-1"), account_id="A-1", amount=5,
                     card_id="K-1", merchant={"id": "M-1", "country": "BD", "category": "GROCERY"},
                     entry_mode="POS")
        assert await send(client, {**card, "entry_mode": "REMOTE"}, 400) == {"error": "INVALID_FIELD"}
        assert (await send(client, card))["balance_after"] == 95
        cash = event(4, "MFS_CASHOUT", customer=customer("A-1"), account_id="A-1", amount=5,
                     agent_id="AG-1", geo="Dhaka")
        assert (await send(client, cash))["balance_after"] == 90
        assert await send(client, verdict(5, 2, "BAD"), 400) == {"error": "INVALID_FIELD"}
        assert await send(client, verdict(5, 9, "FRAUD")) == ACK

    run(scenario)


class ObservedEngine:
    def __init__(self, calls):
        self.calls = calls
        self.default = "APPROVE"

    def set_ruleset(self, rules):
        self.calls.append(("compile", rules["version"]))
        if rules["version"] == "fail-start":
            self.default = rules["default"]["decision"]
            raise CompilationError()
        if rules["version"] == "fail-update":
            raise CompilationError()
        self.default = rules["default"]["decision"]

    def record(self, event):
        self.calls.append(("record", event["seq"]))

    def evaluate(self, event, available_balance, confirmed_fraud_payees):
        self.calls.append(("evaluate", event["seq"], available_balance, confirmed_fraud_payees))
        if event.get("memo") == "freeze":
            return RuleOutcome("DECLINE", ["ACCOUNT_TAKEOVER"], ["freeze"], True, {})
        if event.get("memo") == "hold":
            return RuleOutcome("HOLD", ["ACCOUNT_TAKEOVER"], ["hold"], False, {})
        return RuleOutcome(self.default, ["NONE"], [], False, {
            "counterparty.confirmed_fraud": event["counterparty"]["account_id"] in confirmed_fraud_payees
        })


def test_holds_verdicts_internal_transfers_and_freeze(monkeypatch):
    calls = []
    monkeypatch.setattr(bank, "RuleEngine", lambda: ObservedEngine(calls))

    async def scenario(client):
        await send(client, start())
        hold = await send(client, transfer(2, 30, payee="A-2", memo="hold"))
        assert (hold["decision"], hold["balance_after"], hold["matched_rules"]) == ("HOLD", 70, ["hold"])
        assert (await send(client, transfer(3, 1, sender="A-2")))["reason_codes"] == ["INSUFFICIENT_FUNDS"]
        assert await send(client, verdict(4, 2, "LEGIT")) == ACK
        assert await send(client, verdict(5, 2, "LEGIT")) == ACK

        overflow = await send(client, transfer(6, 25, payee="A-2", memo="hold"))
        assert (overflow["decision"], overflow["balance_after"]) == ("APPROVE", 45)
        assert overflow["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert overflow["matched_rules"] == ["hold"]
        assert (await send(client, transfer(7, 55, sender="A-2")))["balance_after"] == 0

        hour = "2026-12-10T23:00:00+06:00"
        held = await send(client, transfer(8, 30, payee="X-2", ts=hour, memo="hold"))
        assert (held["decision"], held["balance_after"]) == ("HOLD", 15)
        for seq in (9, 10):
            await send(client, verdict(seq, 8, "FRAUD", ts=f"2026-12-10T23:00:{seq:02}+06:00"))
        fraud = await send(client, transfer(11, 5, payee="X-2", ts="2026-12-10T23:00:11+06:00"))
        assert fraud["facts"]["counterparty.confirmed_fraud"] is True
        assert fraud["balance_after"] == 40
        assert await send(client, verdict(12, 11, "FRAUD", ts="2026-12-10T23:00:12+06:00")) == ACK

        freeze = await send(client, transfer(13, 10, memo="freeze", ts="2026-12-10T23:00:13+06:00"))
        assert freeze["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
        frozen = await send(client, transfer(14, 100, ts="2026-12-10T23:00:14+06:00"))
        assert (frozen["reason_codes"], frozen["balance_after"]) == (["ACCOUNT_FROZEN"], 40)
        assert frozen["matched_rules"] == frozen["actions"] == []
        incoming = await send(client, salary(15, 2**33, ts="2026-12-10T23:00:15+06:00"))
        assert (incoming["decision"], incoming["balance_after"]) == ("APPROVE", 40 + 2**33)
        assert [call[1] for call in calls if call[0] == "record"] == list(range(1, 16))
        assert [call[1] for call in calls if call[0] == "evaluate"] == [2, 6, 7, 8, 11, 13]

    run(scenario)


def test_verdict_marks_approved_and_declined_transfer_payees(monkeypatch):
    calls = []
    monkeypatch.setattr(bank, "RuleEngine", lambda: ObservedEngine(calls))

    async def scenario(client):
        await send(client, start())
        approved = await send(client, transfer(2, 30, payee="X-2"))
        assert approved["decision"] == "APPROVE"
        assert approved["facts"]["counterparty.confirmed_fraud"] is False
        assert (await send(client, transfer(3, 80, payee="X-3")))["decision"] == "DECLINE"
        assert await send(client, verdict(4, 2, "FRAUD")) == ACK
        assert await send(client, verdict(5, 3, "FRAUD")) == ACK
        for seq, payee, balance in [(6, "X-2", 60), (7, "X-3", 50)]:
            result = await send(client, transfer(seq, payee=payee))
            assert result["facts"]["counterparty.confirmed_fraud"] is True
            assert result["balance_after"] == balance

    run(scenario)


def test_compilation_failure_is_stored_and_history_is_ordered(monkeypatch):
    calls = []
    monkeypatch.setattr(bank, "RuleEngine", lambda: ObservedEngine(calls))

    async def scenario(client):
        error = {"error": "COMPILATION_FAILED"}
        opening = start(rules=ruleset("HOLD", version="fail-start"))
        assert await send(client, opening, 422) == error
        assert await send(client, opening, 422) == error
        original = transfer(2)
        assert (await send(client, original))["decision"] == "HOLD"
        update = event(3, "RULES_UPDATE", rules=ruleset("DECLINE", version="fail-update"))
        assert await send(client, update, 422) == error
        assert (await send(client, transfer(4)))["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert await send(client, event(5, "RULES_UPDATE", rules=ruleset("DECLINE"))) == ACK
        assert await send(client, update, 422) == error
        assert (await send(client, original))["decision"] == "HOLD"
        assert (await send(client, transfer(6)))["decision"] == "DECLINE"
        assert [call[1] for call in calls if call[0] == "record"] == list(range(1, 7))

    run(scenario)


def test_unexpected_bank_crash_resolves_waiters_and_advances(monkeypatch):
    original = bank.Bank.process
    failed_calls = []

    def crash_once(self, payload, deadline):
        if payload["seq"] == 2:
            failed_calls.append(payload["seq"])
            raise RuntimeError("simulated bank fault")
        return original(self, payload, deadline)

    monkeypatch.setattr(bank.Bank, "process", crash_once)

    async def scenario(client):
        await send(client, start(gap_ms=2_000))
        later = asyncio.create_task(send(client, transfer(3)))
        await asyncio.sleep(0.03)
        assert not later.done()
        failed = transfer(2)
        error = {"error": "PROCESSING_FAILED"}
        assert await send(client, failed, 503) == error
        assert await send(client, failed, 503) == error
        assert await send(client, transfer(2, 20), 409) == {"error": "PAYLOAD_MISMATCH"}
        assert (await asyncio.wait_for(later, timeout=1))["balance_after"] == 90
        assert failed_calls == [2]

    run(scenario)


def test_slow_rules_respect_request_deadline_without_late_debit(monkeypatch):
    release = Event()
    entered = Event()
    monkeypatch.setattr(main, "REQUEST_TIMEOUT", 0.2)
    monkeypatch.setattr(main, "PROCESSING_TIMEOUT", 0.15)

    class SlowEngine(ObservedEngine):
        def evaluate(self, payload, available_balance, confirmed_fraud_payees):
            if payload["seq"] == 2:
                entered.set()
                release.wait(timeout=2)
            return super().evaluate(payload, available_balance, confirmed_fraud_payees)

    monkeypatch.setattr(bank, "RuleEngine", lambda: SlowEngine([]))

    async def scenario(client):
        await send(client, start())
        blocked = transfer(2, 30)
        try:
            error = await asyncio.wait_for(send(client, blocked, 503), timeout=0.8)
            assert error == {"error": "PROCESSING_FAILED"}
            assert entered.is_set()
        finally:
            release.set()
        assert await send(client, blocked, 503) == error
        assert (await send(client, transfer(3)))["balance_after"] == 90

    run(scenario)
