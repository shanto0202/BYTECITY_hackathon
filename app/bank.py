import logging
from collections import Counter
from dataclasses import dataclass
from time import monotonic
from typing import NamedTuple

from rules import CompilationError, RuleEngine

from .validation import MONEY_IN, MONEY_TYPES, internal_recipient


logger = logging.getLogger(__name__)
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


class Reply(NamedTuple):
    status: int
    body: dict


@dataclass(frozen=True)
class Reservation:
    sender: str
    amount: int
    recipient: str | None


def error_reply(status, code):
    return Reply(status, {"error": code})


PROCESSING_FAILED = error_reply(503, "PROCESSING_FAILED")


def require_time(deadline):
    if monotonic() >= deadline:
        raise TimeoutError("Event processing deadline expired")


def money_reply(decision, reasons, balance, *, matched=(), actions=(), facts=None, explanation):
    return Reply(200, {
        "decision": decision,
        "reason_codes": list(reasons),
        "matched_rules": list(matched),
        "actions": list(actions),
        "balance_after": balance,
        "facts": {} if facts is None else dict(facts),
        "explanation": explanation,
    })


class Bank:
    def __init__(self, config):
        self.owners = {a["account_id"]: a["customer_id"] for a in config["accounts"]}
        self.balances = {a["account_id"]: a["balance"] for a in config["accounts"]}
        self.hold_capacity = config["hold_capacity_per_hour"]
        self.holds_by_hour = Counter()
        self.holds = {}
        self.frozen = set()
        self.transfer_payees = {}
        self.fraud_payees = set()
        self.engine = RuleEngine()

    def process(self, event, deadline):
        require_time(deadline)
        kind = event["type"]
        if kind in MONEY_TYPES:
            reply = self.money(event, deadline)
            if kind == "TRANSFER":
                self.transfer_payees[event["seq"]] = event["counterparty"]["account_id"]
        elif kind == "SESSION_START":
            reply = self.compile(event["config"]["rules"])
        elif kind == "RULES_UPDATE":
            reply = self.compile(event["rules"])
        elif kind == "ANALYST_VERDICT":
            self.verdict(event)
            reply = Reply(200, ACK)
        else:
            reply = Reply(200, ACK)

        try:
            self.engine.record(event)
        except Exception:
            logger.exception("Could not record event of type %s", kind)
        return reply

    def compile(self, ruleset):
        try:
            self.engine.set_ruleset(ruleset)
        except CompilationError:
            return error_reply(422, "COMPILATION_FAILED")
        return Reply(200, ACK)

    def money(self, event, deadline):
        account = event["account_id"]
        balance = self.balances[account]
        amount = event["amount"]

        if event["type"] in MONEY_IN:
            self.balances[account] += amount
            return money_reply("APPROVE", ["NONE"], self.balances[account],
                               explanation="Incoming funds credited.")
        if account in self.frozen:
            return money_reply("DECLINE", ["ACCOUNT_FROZEN"], balance,
                               explanation="This account is frozen.")
        if amount > balance:
            return money_reply("DECLINE", ["INSUFFICIENT_FUNDS"], balance,
                               explanation="The available balance is below the payment amount.")

        outcome = self.engine.evaluate(event, balance, set(self.fraud_payees))
        decision = outcome.decision
        reasons = outcome.reason_codes
        matched = list(outcome.matched_rules)
        facts = dict(outcome.facts)
        actions = []
        recipient = internal_recipient(event)
        # The validated timestamp already uses Dhaka time. Include the date across midnight.
        hour = event["ts"][:13]

        if decision == "HOLD" and self.holds_by_hour[hour] >= self.hold_capacity:
            decision = "APPROVE"
            reasons = ["HOLD_CAPACITY_EXCEEDED"]
            explanation = "Approved because the analyst hold capacity for this hour was used."
        else:
            source = ", ".join(matched) if matched else "the ruleset default"
            explanation = f"{decision} by {source} ({', '.join(reasons)})."

        if decision == "DECLINE" and outcome.freeze:
            actions.append({"type": "FREEZE", "account_id": account})

        after = balance - amount if decision in ("HOLD", "APPROVE") else balance
        reply = money_reply(
            decision, reasons, after, matched=matched, actions=actions,
            facts=facts, explanation=explanation,
        )
        # Evaluation can run slowly in a thread. Apply its result only while the
        # original delivery is still eligible to affect the ledger.
        require_time(deadline)
        if actions:
            self.frozen.add(account)

        if decision == "HOLD":
            self.holds_by_hour[hour] += 1
            self.holds[event["seq"]] = Reservation(account, amount, recipient)
            self.balances[account] = after
        elif decision == "APPROVE":
            self.balances[account] = after
            if recipient is not None:
                self.balances[recipient] += amount

        return reply

    def verdict(self, event):
        ref = event["ref_seq"]
        hold = self.holds.pop(ref, None)
        if event["verdict"] == "FRAUD":
            if ref in self.transfer_payees:
                self.fraud_payees.add(self.transfer_payees[ref])
            if hold is not None:
                self.balances[hold.sender] += hold.amount
        elif hold is not None and hold.recipient is not None:
            self.balances[hold.recipient] += hold.amount
