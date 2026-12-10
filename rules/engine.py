"""Public API of the rule engine (frozen, see CONTRACT.md). Person A."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .compiler import UNDEFINED, compile_rule_text
from .evaluator import collect_facts, combine, eval_cond
from .features import BUILTINS, FEATURES, History, MONEY_OUT, getp


class CompilationError(Exception):
    """Raised by RuleEngine.set_ruleset when the ruleset cannot be compiled -> HTTP 422."""


@dataclass
class RuleOutcome:
    decision: str = "APPROVE"
    reason_codes: list = field(default_factory=lambda: ["NONE"])
    matched_rules: list = field(default_factory=list)
    freeze: bool = False
    facts: dict = field(default_factory=dict)


_text_cache: dict = {}


def _compile_text(text: str) -> dict:
    r = _text_cache.get(text)
    if r is None:
        r = compile_rule_text(text)
        if len(_text_cache) < 5000:
            _text_cache[text] = r
    return r


class RuleEngine:
    """One instance per session (night)."""

    def __init__(self) -> None:
        self.default = {"decision": "APPROVE", "reason": "NONE"}
        self.rules: list[dict] = []
        self.facts_needed: list[str] = []
        self.history = History()
        self._installed = False

    # -------------------------------------------------------------- ruleset
    def set_ruleset(self, ruleset: dict) -> None:
        try:
            default = ruleset.get("default") or {"decision": "APPROVE", "reason": "NONE"}
            default = {"decision": default.get("decision", "APPROVE"), "reason": default.get("reason", "NONE")}
            compiled = []
            for r in ruleset.get("rules") or []:
                if not r.get("enabled", True):
                    continue
                try:
                    c = _compile_text(r.get("text", ""))
                except Exception:
                    c = {"when": {"all": [{"fact": UNDEFINED, "op": "eq", "value": True}]},
                         "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False}, "stop": False}
                compiled.append({"id": r.get("id"), "priority": r.get("priority", 0), **c})
            compiled.sort(key=lambda x: (x["priority"], str(x["id"])))
            needed: list[str] = []
            seen = set()
            for c in compiled:
                s: set = set()
                collect_facts(c["when"], s)
                for name in sorted(s):
                    if name not in seen and not name.startswith("event.") and name != UNDEFINED \
                            and (name in FEATURES or name in BUILTINS):
                        seen.add(name)
                        needed.append(name)
        except Exception as e:  # pragma: no cover - last resort
            if not self._installed:
                # first ruleset of the night failed: keep ITS default, no rules (Rule Language 1.8)
                d = ruleset.get("default") if isinstance(ruleset, dict) else None
                if isinstance(d, dict):
                    self.default = {"decision": d.get("decision", "APPROVE"), "reason": d.get("reason", "NONE")}
                self.rules, self.facts_needed = [], []
                self._installed = True
            raise CompilationError(str(e))
        self.default, self.rules, self.facts_needed = default, compiled, needed
        self._installed = True

    # -------------------------------------------------------------- evaluation
    def evaluate(self, event: dict, available_balance: int, confirmed_fraud_payees) -> RuleOutcome:
        confirmed = confirmed_fraud_payees or set()
        facts: dict[str, Any] = {}
        for name in self.facts_needed:
            try:
                if name in FEATURES:
                    facts[name] = self.history.compute(FEATURES[name], event)
                else:
                    facts[name] = self.history.builtin(name, event, available_balance, confirmed)
            except Exception:
                facts[name] = None

        def get(name: str):
            if name.startswith("event."):
                if name == "event.type":
                    return event.get("type")
                return getp(event, name[6:])
            return facts.get(name)

        matched = []
        for r in self.rules:
            try:
                ok = eval_cond(r["when"], get)
            except Exception:
                ok = False
            if ok:
                matched.append(r)
                if r["stop"]:
                    break
        decision, reasons, freeze = combine(self.default, matched)
        return RuleOutcome(decision, reasons, [m["id"] for m in matched], freeze, facts)

    def record(self, event: dict) -> None:
        try:
            self.history.add(event)
        except Exception:
            pass
