"""Condition evaluation (Rule Language §1.3-1.4). Person A."""
from __future__ import annotations

import unicodedata
from typing import Any, Callable

MISSING = None  # missing and null are equivalent in the language


def _tc(v: Any) -> str:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "num"
    if isinstance(v, str):
        return "str"
    return "other"


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def eval_leaf(fv: Any, op: str, value: Any) -> bool:
    if op == "is_missing":
        return fv is None
    if fv is None:
        return False
    if op in ("eq", "neq"):
        if _tc(fv) != _tc(value) or value is None:
            return False
        same = fv == value
        return same if op == "eq" else not same
    if op in ("gt", "gte", "lt", "lte"):
        if _tc(fv) != "num" or _tc(value) != "num":
            return False
        return {"gt": fv > value, "gte": fv >= value, "lt": fv < value, "lte": fv <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        hit = any(_tc(e) == _tc(fv) and e == fv for e in value)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if not isinstance(fv, str) or not isinstance(value, list):
            return False
        h = _norm(fv)
        return any(isinstance(e, str) and _norm(e) in h for e in value)
    return False


def eval_cond(c: dict, get: Callable[[str], Any]) -> bool:
    if "all" in c:
        return all(eval_cond(x, get) for x in c["all"])
    if "any" in c:
        return any(eval_cond(x, get) for x in c["any"])
    if "not" in c:
        return not eval_cond(c["not"], get)
    return eval_leaf(get(c["fact"]), c["op"], c.get("value"))


def collect_facts(c: dict, out: set) -> None:
    if "all" in c:
        for x in c["all"]:
            collect_facts(x, out)
    elif "any" in c:
        for x in c["any"]:
            collect_facts(x, out)
    elif "not" in c:
        collect_facts(c["not"], out)
    else:
        out.add(c["fact"])


SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def combine(default: dict, matched: list[dict]) -> tuple[str, list[str], bool]:
    """Combine matched rules -> (decision, reason_codes, freeze).

    ASSUMPTION (the statement does not spell it out): final decision = most severe matched decision
    (DECLINE > HOLD > APPROVE); reasons = reasons of the matched rules carrying that decision, in evaluation
    order, de-duplicated, NONE dropped when a real reason exists. Freeze: final DECLINE and any matched
    DECLINE rule has freeze.
    """
    if not matched:
        return default["decision"], [default["reason"]], False
    final = max((m["then"]["decision"] for m in matched), key=lambda d: SEVERITY[d])
    reasons: list[str] = []
    for m in matched:
        if m["then"]["decision"] == final:
            r = m["then"]["reason"]
            if r not in reasons:
                reasons.append(r)
    real = [r for r in reasons if r != "NONE"]
    reasons = real or ["NONE"]
    freeze = final == "DECLINE" and any(
        m["then"]["decision"] == "DECLINE" and m["then"].get("freeze") for m in matched)
    return final, reasons, freeze
