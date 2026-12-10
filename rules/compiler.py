"""English rule text -> compiled rule. Deterministic, stdlib only. Person A.

Pipeline: outcome extraction -> condition cleanup -> protect quotes/lists -> lex (grouping words + connectives)
-> recursive-descent grouping -> leaf recognition (fact by meaning, operator, value).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from .features import FEATURES, OUT4

UNDEFINED = "__undefined__"
NUMW = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
REASONS = {
    "account takeover": "ACCOUNT_TAKEOVER", "mule activity": "MULE_ACTIVITY",
    "social engineering scam": "SOCIAL_ENGINEERING_SCAM", "card testing": "CARD_TESTING",
    "dormant reactivation": "DORMANT_REACTIVATION", "no fraud reason": "NONE",
}


def norm(t: str) -> str:
    t = (t.replace("“", '"').replace("”", '"').replace("‘", "'")
         .replace("’", "'").replace(" ", " ").replace("–", "-").replace("−", "-"))
    return re.sub(r"\s+", " ", t).strip()


# ----------------------------------------------------------------------------- outcome
_STOP_T = re.compile(r"(?:,\s*)?(?:(?:and|then)\s+)?(?:do not|don't|dont|never)\s+check\s+(?:any\s+)?(?:further|more|other|remaining)\s+rules?", re.I)
_STOP_F = re.compile(r"(?:,\s*)?(?:(?:and|then)\s+)?(?:keep|continue)\s+checking(?:\s+the\s+rest|\s+the\s+remaining(?:\s+rules)?|\s+further\s+rules|\s+other\s+rules)?", re.I)
_FREEZE = re.compile(r"(?:,\s*)?(?:(?:and|then)\s+)?freeze\s+the\s+account", re.I)
_REASON = re.compile(r"(?:,\s*)?(?:as|with|for)\s+(?:an?\s+)?(account takeover|mule activity|social engineering scam|card testing|dormant reactivation|no fraud reason)", re.I)
_DECISION = re.compile(r"\b(approve|hold|decline)\b(?:\s+(?:it|this|that|the\s+(?:transfer|payment|transaction|event|cash-?out)))?(?:\s+for\s+the\s+analysts)?(?:\s*\([^)]*\))?", re.I)


def extract_outcome(text: str):
    t = text
    stop = False
    m = _STOP_T.search(t)
    if m:
        stop = True
        t = t[:m.start()] + " ¦ " + t[m.end():]
    else:
        m = _STOP_F.search(t)
        if m:
            t = t[:m.start()] + " ¦ " + t[m.end():]
    freeze = False
    m = _FREEZE.search(t)
    if m:
        freeze = True
        t = t[:m.start()] + " ¦ " + t[m.end():]
    reason = "NONE"
    m = _REASON.search(t)
    if m:
        reason = REASONS[m.group(1).lower()]
        t = t[:m.start()] + " ¦ " + t[m.end():]
    decision = None
    m = _DECISION.search(t)
    if m:
        decision = m.group(1).upper()
        t = t[:m.start()] + " ¦ " + t[m.end():]
    return decision, reason, freeze, stop, t


# ----------------------------------------------------------------------------- protect / lex
_KIND = r"(?:transfers?|mfs cash-?outs?|cash-?outs?|card (?:payments?|transactions?)|bill payments?|log-?ins?|logins?)"
_KINDRUN = re.compile(rf"\b{_KIND}(?:\s*(?:,\s*or|,\s*and|,|or|and)\s*{_KIND})+\b", re.I)

_TOK = re.compile(
    r"(?P<NOT>\bit is not the case that\b)"
    r"|(?P<ALLN>\ball (?:of )?(?:these|the following|those)(?: (?P<an>two|three|four|five|six))?(?: things| conditions)?(?: (?:are true|hold|are met|come together))?\s*:?)"
    r"|(?P<ANYN>\b(?:any one|any|at least one|one) of (?:these|the following|those)(?: (?P<bn>two|three|four|five|six))?(?: things| conditions)?(?: (?:is true|holds|is met))?\s*:?)"
    r"|(?P<NTH>\b(?P<cn>two|three|four|five|six|\d) (?:things|conditions)(?: (?:come together|are true|hold|are met|all hold|must hold|all come together))?\s*:?)"
    r"|(?P<AND>,?\s*\band\b(?: on top of (?:both of )?(?:that|those|these|all of those)| in addition(?: to (?:that|those))?| also)?)"
    r"|(?P<OR>(?<!missing),?\s*\bor\b(?!\s+null))"
    r"|(?P<BOTH>\bboth\b)"
    r"|(?P<EITHER>\beither\b)"
    r"|(?P<COMMA>[,;:])",
    re.I)


def protect(cond: str):
    store: list[list[str]] = []
    cond = re.sub(r"contains any of (?:these|the following)\s*(?:,\s*ignoring case)?\s*:?", " containsany ", cond, flags=re.I)
    cond = re.sub(r"contains any of\s*(?:,\s*ignoring case)?\s*:?", " containsany ", cond, flags=re.I)
    cond = re.sub(r"(?<!any )(?<!least )\b(one|none) of (?:these|the following)\s*:?", r" \1 of ", cond, flags=re.I)
    # numeric value lists: "one of 0, 1, 2" -> quoted-style placeholders holding ints
    def numlist(m):
        ph = []
        for x in re.findall(r"-?\d+", m.group(2)):
            store.append([int(x)])
            ph.append(f"«q{len(store)-1}»")
        return f" {m.group(1)} of " + ", ".join(ph) + " "
    cond = re.sub(r"\b(one|none) of\s+(-?\d+(?:\s*(?:,\s*or|,\s*and|,|or|and)\s*-?\d+)*)", numlist, cond, flags=re.I)
    # quoted strings
    def q(m):
        store.append([m.group(1)])
        return f" «q{len(store)-1}» "
    cond = re.sub(r'"([^"]*)"', q, cond)
    # runs of quoted strings -> one list placeholder
    lists: list[list[str]] = []

    def run(m):
        ids = [int(x) for x in re.findall(r"«q(\d+)»", m.group(0))]
        lists.append([store[i][0] for i in ids])
        return f" «l{len(lists)-1}» "
    cond = re.sub(r"«q\d+»(?:\s*(?:,\s*or|,\s*and|,|or|and)\s*«q\d+»)*", run, cond)
    cond = re.sub(r"\([^)]*\)", " ", cond)
    cond = re.sub(r"\bor (more|less|fewer)\b", lambda m: " or" + ("more" if m.group(1) == "more" else "less") + " ", cond, flags=re.I)
    cond = re.sub(r"\bor(more|less)\b", lambda m: " or" + m.group(1), cond, flags=re.I)
    cond = re.sub(r"\bor (older|younger|higher|lower)\b", lambda m: " or" + ("more" if m.group(1) in ("older", "higher") else "less") + " ", cond, flags=re.I)

    def kr(m):
        return re.sub(r"\s*(?:,\s*or|,\s*and|,|or|and)\s*", "+", m.group(0))
    cond = _KINDRUN.sub(kr, cond)
    return cond, lists


def clean_condition(t: str) -> str:
    t = t.replace("¦", " ")
    t = re.sub(r"\bonce (?:that|it|this|all of (?:that|this)) (?:matches|is true|holds|happens)\b", " ", t, flags=re.I)
    t = re.sub(r"\b(?:in that case|if so)\b", " ", t, flags=re.I)
    t = re.sub(r"(?<!\d)\.(?!\d)", " ", t)
    t = re.sub(r"\bthen\b", " ", t, flags=re.I)
    t = t.strip(" ,;:")
    t = re.sub(r"^(?:and\s+)?(?:if|when|whenever|in case|where|provided that|only if|only when)\b", "", t.strip(), flags=re.I).strip(" ,;:")
    t = re.sub(r"\b(?:and|or)\s*$", "", t.strip()).strip(" ,;:")
    return t


def lex(cond: str):
    toks = []
    pos = 0
    for m in _TOK.finditer(cond):
        if m.start() > pos:
            toks.append(("TEXT", cond[pos:m.start()]))
        kind = m.lastgroup
        n = None
        if kind == "ALLN":
            n = NUMW.get((m.group("an") or "").lower())
        elif kind == "ANYN":
            n = NUMW.get((m.group("bn") or "").lower())
        elif kind == "NTH":
            c = m.group("cn").lower()
            n = NUMW.get(c) or (int(c) if c.isdigit() else None)
        if kind in ("an", "bn", "cn"):
            continue
        toks.append((kind, n))
        pos = m.end()
    if pos < len(cond):
        toks.append(("TEXT", cond[pos:]))
    return toks


_AGG = re.compile(r"\bnumber of\b|\bhow many\b|\bsum\b|\btotal\b|\blargest\b|\bbiggest\b|\bhighest\b|\bmaximum\b|minutes? since|time since|containsany|\bpercentage\b")


def _incomplete(v: str) -> bool:
    s = v.lower()
    if not _AGG.search(s):
        return False
    s, _w = strip_window(s)
    return not re.search(r"\d|«l\d+»|missing or null|\btrue\b|\bfalse\b", s)


def merge_incomplete(toks):
    """Re-join a leaf that was cut by commas / and / or inside its own description."""
    toks = list(toks)
    out = []
    i = 0
    while i < len(toks):
        k, v = toks[i]
        if k == "TEXT" and _incomplete(v) and i + 2 < len(toks) and toks[i + 1][0] in ("COMMA", "AND", "OR") \
                and toks[i + 2][0] == "TEXT":
            glue = {"COMMA": " ", "AND": " and ", "OR": " or "}[toks[i + 1][0]]
            toks[i + 2] = ("TEXT", v + glue + toks[i + 2][1])
            i += 2
            continue
        out.append(toks[i])
        i += 1
    return out


class Parser:
    def __init__(self, toks, lists):
        self.t = toks
        self.lists = lists

    def item(self, i):
        t = self.t
        if i >= len(t):
            return None, i
        k, v = t[i]
        if k == "NOT":
            node, j = self.item(i + 1)
            return ({"not": node} if node else None), j
        if k == "BOTH":
            items, _, j = self.seq(i + 1, "AND", 2)
            return self.wrap("all", items), j
        if k == "EITHER":
            items, _, j = self.seq(i + 1, "OR", None)
            return self.wrap("any", items), j
        if k == "ALLN":
            items, _, j = self.seq(i + 1, "AND", v)
            return self.wrap("all", items), j
        if k == "NTH":
            items, _, j = self.seq(i + 1, "AND", v)
            return self.wrap("all", items), j
        if k == "ANYN":
            items, _, j = self.seq(i + 1, "OR", v)
            return self.wrap("any", items), j
        if k == "TEXT":
            return parse_leaf(v, self.lists), i + 1
        return None, i + 1

    @staticmethod
    def wrap(kind, items):
        if not items:
            return {kind: []}
        if len(items) == 1:
            return items[0]
        return {kind: items}

    def seq(self, i, conn, maxitems):
        items = []
        t = self.t
        node, i = self.item(i)
        if node is not None:
            items.append(node)
        while i < len(t) and (maxitems is None or len(items) < maxitems):
            k = t[i][0]
            if k in ("AND", "OR", "COMMA"):
                if k != "COMMA":
                    if conn is None:
                        conn = k
                    elif k != conn:
                        break
                node, j = self.item(i + 1)
                i = j
                if node is not None:
                    items.append(node)
            elif k == "TEXT":
                node, j = self.item(i)
                if j == i:
                    break
                i = j
                if node is not None:
                    items.append(node)
            else:
                node, j = self.item(i)
                if j == i:
                    break
                i = j
                if node is not None:
                    items.append(node)
        return items, conn, i


# ----------------------------------------------------------------------------- leaf recognition
def _num(s: str) -> Optional[int]:
    return int(s)


def strip_window(s: str):
    m = re.search(r"(?:in|within|during|over|across|for)\s+(?:the\s+)?(?:last\s+|past\s+|previous\s+|preceding\s+)?(\d+)\s+minutes?(?:\s+(?:before|prior to|leading up to|up to)\s+(?:and including\s+)?(?:this|the current)(?:\s+(?:one|event|payment|transaction|transfer|cash-?out))?)?", s)
    if not m:
        m = re.search(r"(\d+)\s+minutes?\s+(?:before|prior to)\s+(?:and including\s+)?(?:this|the current)(?:\s+(?:one|event|payment|transaction|transfer))?", s)
    if not m:
        return s, None
    return s[:m.start()] + " " + s[m.end():], int(m.group(1))


def numeric_op(s: str):
    """-> (op, value) or None"""
    s = s.replace("taka", " ")
    pats = [
        (r"(-?\d+)\b[^\d]{0,25}?\bormore\b", "gte"),
        (r"\bat least (-?\d+)", "gte"),
        (r"(-?\d+)\b[^\d]{0,25}?\borless\b", "lte"),
        (r"\b(?:no more than|at most) (-?\d+)", "lte"),
        (r"\bmore than (-?\d+)", "gt"),
        (r"\b(?:less|fewer) than (-?\d+)", "lt"),
        (r"\bis not equal to (?:the number )?(-?\d+)|\bsomething other than (?:the number )?(-?\d+)|\bis not (?:the number )?(-?\d+)", "neq"),
        (r"\b(?:is|equals?|is equal to|exactly|was|were|are|=)\s+(?:exactly\s+)?(?:the number\s+)?(-?\d+)", "eq"),
        (r"(-?\d+)", "eq"),
    ]
    for p, op in pats:
        m = re.search(p, s)
        if m:
            g = [x for x in m.groups() if x is not None]
            return op, int(g[0])
    return None


def lookup_list(s: str, lists, single=True):
    ids = re.findall(r"«l(\d+)»", s)
    if not ids:
        return None
    return lists[int(ids[0])]


def str_op(s: str, lists):
    """generic string operator on placeholders -> (op, value) or None"""
    vals = lookup_list(s, lists)
    if "missing or null" in s or re.search(r"\bis missing\b", s):
        return "is_missing", None
    if vals is None:
        return None
    if re.search(r"contains ?any", s):
        return "contains_any", vals
    if re.search(r"\bnone of\b|\bnot one of\b", s):
        return "not_in", vals
    if re.search(r"\bone of\b", s):
        return "in", vals
    if re.search(r"\bis not equal to\b|\bsomething other than\b|\bis not\b|\bother than\b|\bisn't\b|\bdoes not equal\b", s):
        return "neq", vals[0]
    return "eq", vals[0]


def leaf(fact, op, value):
    return {"fact": fact, "op": op, "value": value}


def undefined_leaf():
    return leaf(UNDEFINED, "eq", True)



def num_leaf(fact, s, lists):
    """Leaf over a numeric fact. Handles is_missing, a quoted string (type mismatch tests) and plain numbers."""
    if re.search(r"missing or null|\bis missing\b", s):
        return leaf(fact, "is_missing", None)
    if lookup_list(s, lists) is not None and not re.search(r"\d", re.sub(r"«l\d+»", " ", s)):
        so = str_op(s, lists)
        if so:
            return leaf(fact, *so)
    ml = re.search(r"\b(is one of|is none of|one of|none of)\s+(-?\d+(?:\s*(?:,\s*or|,\s*and|,|or|and)\s*-?\d+)*)", s)
    if ml:
        nums = [int(x) for x in re.findall(r"-?\d+", ml.group(2))]
        return leaf(fact, "not_in" if "none" in ml.group(1) else "in", nums)
    no = numeric_op(re.sub(r"«l\d+»", " ", s))
    return leaf(fact, *no) if no else undefined_leaf()


def bool_leaf(fact, val, s, lists):
    """Leaf over a boolean fact; honours 'the number N' / 'the string "x"' type probes and explicit true/false."""
    if re.search(r"missing or null|\bis missing\b", s):
        return leaf(fact, "is_missing", None)
    m = re.search(r"the number (-?\d+)", s)
    if m:
        return leaf(fact, "neq" if re.search(r"not equal|other than", s) else "eq", int(m.group(1)))
    if lookup_list(s, lists) is not None:
        so = str_op(s, lists)
        if so:
            return leaf(fact, *so)
    if re.search(r"\bfalse\b", s):
        val = False
    elif re.search(r"\btrue\b", s):
        val = True
    if re.search(r"is not equal to|something other than", s) and re.search(r"\b(?:true|false)\b", s):
        return leaf(fact, "neq", val)
    return leaf(fact, "eq", val)


# kinds ---------------------------------------------------------------------------
def detect_kinds(s: str) -> frozenset:
    k = set()
    if re.search(r"outgoing (?:payment|transaction|transfer|money)", s):
        k |= OUT4
    else:
        if re.search(r"\btransfers?\b", s):
            k.add("TRANSFER")
        if re.search(r"cash-?outs?", s):
            k.add("MFS_CASHOUT")
        if re.search(r"card (?:payments?|transactions?|charges?|purchases?)", s):
            k.add("CARD_TXN")
        if re.search(r"bill payments?", s):
            k.add("BILL_PAY")
    if re.search(r"\blog-?ins?\b|\blogins\b|logged in|log in|log-in", s):
        k.add("LOGIN")
    return frozenset(k)


def detect_key(s: str) -> Optional[str]:
    if re.search(r"same payee|payee account|this payee|same beneficiary|to the same payee|same recipient", s):
        return "payee"
    if re.search(r"same device|this device|that device|on the device|from the device|one device|a device", s):
        return "device"
    if re.search(r"same card|this card|that card|the card", s):
        return "card"
    if re.search(r"same account|this account|the account|from the account|that account", s):
        return "account"
    if re.search(r"same customer|this customer|the customer|by the customer|customer'?s", s):
        return "customer"
    return None


def detect_feature(s: str, window: Optional[int]):
    """Returns feature name, '' if aggregator-looking but undefined, or None if not a feature phrase."""
    excl = bool(re.search(r"not counting|excluding|without counting|not including|does not count|doesn't count|leaving out|not the current", s))
    incl = (not excl) and bool(re.search(r"including (?:this|the current)|counting (?:this|the current)|(?:this|the current) (?:one|event|payment|transfer) (?:included|counts|also counts|too)|also counts?|counting itself|and this one|plus this one|this one included", s))
    kinds = detect_kinds(s)
    key = detect_key(s)
    fail = bool(re.search(r"failed|fail to|failure|unsuccessful|did not succeed|not successful", s))
    agg = None
    distinct_field = None
    if re.search(r"number of (?:different|distinct|unique)|how many (?:different|distinct|unique)|(?:different|distinct|unique) (?:values|accounts|devices|customers|agents|senders|people|payers|users)", s):
        agg = "distinct"
    elif re.search(r"\bnumber of\b|\bhow many\b|\bcount of\b|\btimes\b|has (?:already )?(?:sent|made|failed|done|had|paid|cashed|received)|(?:already )?(?:sent|made|failed to log in)\b", s) and window:
        agg = "count"
    elif re.search(r"\bsum\b|\btotal\b|add up|in total|altogether", s):
        agg = "sum"
    elif re.search(r"\blargest\b|\bbiggest\b|\bhighest\b|\bmaximum\b|\bmax\b|\bgreatest\b", s):
        agg = "max"
    if agg is None and window is None:
        # mins since / last-field
        if re.search(r"memo", s) and re.search(r"latest|last|most recent|previous", s):
            if "MFS_CASHOUT" in kinds or "outgoing" in s:
                return "f.last_out_memo"
            return "f.last_memo"
        if re.search(r"reset method|method of the (?:latest|last|most recent) password reset|password (?:was )?reset (?:by|via|through|using)", s) and re.search(r"latest|last|most recent|method", s):
            return "f.last_reset_method"
        if re.search(r"new device|device .*moved to|device after|device .*changed to|latest device", s) and not re.search(r"minutes", s):
            return "f.new_device"
        if re.search(r"minutes? ago|minutes? since|\bsince\b|ago\b|how long|\bagO\b|time since|minutes? (?:have )?passed", s) or re.search(r"(?:latest|last|most recent) (?:sim|device|password|failed|login|outgoing)", s):
            if re.search(r"sim[- ]?swap|sim was swapped|sim card", s):
                return "f.mins_since_sim_swap"
            if re.search(r"device change|changed (?:their |the )?device|moved the account", s):
                return "f.mins_since_device_change"
            if re.search(r"password reset|password was reset|reset", s):
                return "f.mins_since_reset"
            if fail and re.search(r"log-?in|logged|log in", s):
                return "f.mins_since_fail"
            if re.search(r"log-?in|logged|log in", s):
                return "f.mins_since_login"
            if re.search(r"outgoing|payment|transfer|cash-?out|transaction|activity", s):
                return "f.mins_since_out"
        return None
    if agg is None:
        # window present but no explicit aggregator word: failed logins etc.
        if kinds:
            agg = "count"
        else:
            return None
    # filters
    filt = None
    if "LOGIN" in kinds and fail:
        filt = "fail"
    if re.search(r"(?:at most|no more than|up to|of)\s*100\b(?:\s*taka)?(?:\s*orless)?", s) and kinds == {"CARD_TXN"} or re.search(r"\b100\b(?:\s*taka)?\s*orless", s):
        filt = "small"
    if re.search(r"10000\b(?:\s*taka)?\s*ormore|at least 10000", s) and ("TRANSFER" in kinds or "MFS_CASHOUT" in kinds) and agg == "count":
        filt = "big"
    if agg == "sum" and re.search(r"never paid|new payee|first time|not paid before|first_seen|payees? (?:they|the customer|this customer) (?:has|have) never", s):
        filt = "newpayee"
    cands = [f for f in FEATURES.values() if f.agg == agg]
    if kinds:
        c2 = [f for f in cands if f.types == kinds]
        if not c2 and "LOGIN" in kinds and fail:
            c2 = [f for f in cands if f.types == frozenset({"LOGIN"})]
        cands = c2
    cands = [f for f in cands if f.filt == filt]
    if window is not None:
        cands = [f for f in cands if f.window == window]
    if not cands:
        return ""
    if len(cands) > 1:
        c2 = [f for f in cands if f.incl == incl]
        if c2:
            cands = c2
    if len(cands) > 1:
        kd = key
        c2 = [f for f in cands if f.key == kd]
        if c2:
            cands = c2
    if len(cands) > 1 and agg == "count" and "LOGIN" in kinds:
        want = "device" if key == "device" else "customer"
        c2 = [f for f in cands if f.key == want]
        if c2:
            cands = c2
    f = cands[0]
    # if only the "other" inclusion exists, accept it (exact keyword exists for that window)
    return f.name


ENUM_RAIL = {"npsb": "NPSB", "beftn": "BEFTN", "rtgs": "RTGS", "internal": "INTERNAL"}
ENUM_SEG = [("elderly", "ELDERLY"), ("student", "STUDENT"), ("salaried", "SALARIED"), ("business", "BUSINESS"),
            ("expat", "EXPAT_FAMILY"), ("general", "GENERAL")]
EVENT_TYPES = [
    (r"sim[- ]?swap", "SIM_SWAP"), (r"device change", "DEVICE_CHANGE"), (r"password reset", "PASSWORD_RESET"),
    (r"beneficiary add", "BENEFICIARY_ADD"), (r"card payment|card transaction", "CARD_TXN"),
    (r"bill payment", "BILL_PAY"), (r"mfs cash-?out|cash-?out", "MFS_CASHOUT"), (r"salary credit", "SALARY_CREDIT"),
    (r"incoming remittance|remittance", "REMITTANCE_IN"), (r"analyst verdict", "ANALYST_VERDICT"),
    (r"\blog-?in\b", "LOGIN"), (r"\btransfer\b", "TRANSFER"),
]


def enum_leaf(fact: str, s: str, lists):
    """eq/neq/in/not_in over enumerations spoken in plain words or quoted."""
    neg = bool(re.search(r"\bnot\b|\bother than\b|\bisn't\b|\bnone of\b", s))
    vals = lookup_list(s, lists)
    if vals is not None:
        op = str_op(s, lists)
        if op:
            return leaf(fact, op[0], op[1])
    found = []
    if fact == "event.rail":
        found = [v for k, v in ENUM_RAIL.items() if re.search(rf"\b{k}\b", s)]
    elif fact == "event.customer.segment":
        found = [v for k, v in ENUM_SEG if re.search(rf"\b{k}", s)]
    elif fact == "event.customer.age_band":
        m = re.search(r"\b(\d\d)\s*(?:-|to)\s*(\d\d)\b", s)
        if m:
            found = [f"{m.group(1)}-{m.group(2)}"]
        elif re.search(r"60\+|\b60\b", s):
            found = ["60+"]
    elif fact == "event.entry_mode":
        if re.search(r"online", s):
            found = ["ONLINE"]
        elif re.search(r"point of sale|\bpos\b|in person|in-store|in store", s):
            found = ["POS"]
    elif fact == "event.verdict":
        found = ["FRAUD"] if "fraud" in s else (["LEGIT"] if "legit" in s else [])
    elif fact == "event.type":
        for p, v in EVENT_TYPES:
            if re.search(p, s):
                found = [v]
                break
    if not found:
        return undefined_leaf()
    if len(found) > 1 or re.search(r"\bone of\b", s):
        return leaf(fact, "not_in" if neg else "in", found)
    return leaf(fact, "neq" if neg else "eq", found[0])


STR_FIELDS = [
    (r"payee'?s? bank|bank of the payee|payee bank|receiving bank|bank the payee", "event.counterparty.bank"),
    (r"payee'?s? name|name of the payee|payee name|payee is named", "event.counterparty.name"),
    (r"payee'?s? account|payee account|account of the payee", "event.counterparty.account_id"),
    (r"beneficiary'?s? bank|saved payee'?s? bank|bank of the (?:saved )?beneficiary", "event.beneficiary.bank"),
    (r"beneficiary'?s? name|saved payee'?s? name|name of the (?:saved )?beneficiary", "event.beneficiary.name"),
    (r"beneficiary account|account (?:that was )?saved as a payee|saved payee'?s? account|account saved", "event.beneficiary.account_id"),
    (r"\bagent\b", "event.agent_id"),
    (r"merchant'?s? country|merchant country|country of the merchant|merchant is in|merchant .*country|country .*merchant", "event.merchant.country"),
    (r"merchant sells|category of the merchant|merchant category|merchant'?s? category|merchant .*category|category .*merchant|sells", "event.merchant.category"),
    (r"merchant", "event.merchant.id"),
    (r"biller|bill category|kind of bill|type of bill|category of the bill", "event.biller_category"),
    (r"who paid the salary|salary .*paid by|source of the salary|salary source|salary came from", "event.source"),
    (r"remittance .*(?:from|came|sent)|source country|came from|sent from abroad|country the (?:money|remittance)", "event.source_country"),
    (r"old device|device before|previous device|moved .* from", "event.old_device_id"),
    (r"new device|device after|moved to|changed to", "event.new_device_id"),
    (r"reset method|method|reset (?:by|via|through|using)|was reset", "event.method"),
    (r"\bmemo\b", "event.memo"),
    (r"card used|card id|card number|\bcard\b", "event.card_id"),
    (r"usual (?:city|district|place|town)|home (?:city|district|geo|town)|lives in", "event.customer.home_geo"),
    (r"customer id|customer is", "event.customer.id"),
    (r"\bdevice\b", "event.device_id"),
    (r"\bgeo\b|location|made in|made from|city|district|\bplace\b|\btown\b", "event.geo"),
]


def parse_leaf(seg: str, lists) -> Optional[dict]:
    s0 = seg.strip()
    s = re.sub(r"\s+", " ", s0.lower()).strip(" ,;:")
    if not re.search(r"[a-z]", s):
        return None
    # empty list statements
    if re.search(r"empty list of conditions", s):
        return {"all": []} if re.search(r"all of|always true", s) else {"any": []}
    s, window = strip_window(s)

    # ---------- built-ins
    if re.search(r"percent|%", s) and re.search(r"monthly|average", s):
        return num_leaf("txn.amount_pct_of_monthly_avg", s, lists)
    if re.search(r"\bbeneficiar", s) and re.search(r"minutes?", s) and re.search(r"added|saved|add\b", s) and re.search(r"payee|beneficiar", s) and re.search(r"since|ago|passed", s):
        if "missing or null" in s:
            return leaf("counterparty.mins_since_beneficiary_add", "is_missing", None)
        return num_leaf("counterparty.mins_since_beneficiary_add", s, lists)
    if re.search(r"confirmed|fraudster", s) and re.search(r"payee|recipient|beneficiary", s) and not window:
        val = not re.search(r"not (?:been )?confirmed|never (?:been )?confirmed|hasn't|has not|isn't|is not|have not|haven't|unconfirmed", s)
        if re.search(r"\bfalse\b", s):
            val = False
        if re.search(r"\btrue\b", s):
            val = True
        return bool_leaf("counterparty.confirmed_fraud", val, s, lists)
    if re.search(r"first paid|days ago|first_seen|first seen", s) and re.search(r"payee|recipient", s) and re.search(r"days?", s) and "minutes" not in s:
        if "missing or null" in s:
            return leaf("counterparty.first_seen_days", "is_missing", None)
        return num_leaf("counterparty.first_seen_days", s, lists)
    if re.search(r"\bhour\b", s) and not re.search(r"hourly|per hour|an hour", s):
        if "missing or null" in s:
            return leaf("txn.hour", "is_missing", None)
        return num_leaf("txn.hour", s, lists)
    if re.search(r"\bbalance\b|could still spend|still spend|available funds|available to spend", s):
        if "missing or null" in s:
            return leaf("account.balance", "is_missing", None)
        return num_leaf("account.balance", s, lists)
    if re.search(r"payee|recipient", s) and re.search(r"never (?:been )?paid|not (?:been )?paid|has not paid|have not paid|hasn't paid|haven't paid|first time|new payee|new to the customer|paid before|already paid|previously paid|existing payee|not a new|is new|never sent|has paid|have paid", s) and not window:
        pos = bool(re.search(r"never (?:been )?paid|not (?:been )?paid before|has not paid|have not paid|hasn't paid|haven't paid|first time|is new|new payee|never sent", s))
        neg_new = bool(re.search(r"not a new|existing payee|already paid|previously paid|has paid|have paid", s)) and not pos
        val = pos and not neg_new
        if re.search(r"\bfalse\b", s):
            val = False
        if re.search(r"\btrue\b", s):
            val = True
        m = re.search(r"the number (-?\d+)", s)
        if m:
            return leaf("counterparty.is_new", "eq", int(m.group(1)))
        m = re.search(r"the string «q?l?(\d+)»", s)
        return bool_leaf("counterparty.is_new", val, s, lists)
    if re.search(r"\bhome\b", s) and not lookup_list(s, lists) and not re.search(r"usual|home_geo", s) and not window:
        val = not re.search(r"\bnot\b|away from|outside|isn't|different from|other than|far from", s)
        if re.search(r"\bfalse\b", s):
            val = False
        if re.search(r"\btrue\b", s):
            val = True
        return bool_leaf("txn.geo_is_home", val, s, lists)

    # ---------- features
    f = detect_feature(s, window)
    if f == "":
        return undefined_leaf()
    if f:
        feat = FEATURES[f]
        if "missing or null" in s:
            return leaf(f, "is_missing", None)
        if feat.agg == "last":
            so = str_op(s, lists)
            if so:
                return leaf(f, *so)
            return undefined_leaf()
        # remove filter numbers so they are not confused with the comparison value
        s2 = s
        if feat.filt == "small":
            s2 = re.sub(r"(?:of\s+)?(?:at most|no more than|up to)?\s*100\s*(?:taka)?\s*(?:orless)?", " ", s2, count=1)
        if feat.filt == "big":
            s2 = re.sub(r"(?:of\s+)?(?:at least)?\s*10000\s*(?:taka)?\s*(?:ormore)?", " ", s2, count=1)
        return num_leaf(f, s2, lists)

    # ---------- event fields
    if "missing or null" in s:
        # figure out the field
        for pat, fact in STR_FIELDS:
            if re.search(pat, s):
                return leaf(fact, "is_missing", None)
        return undefined_leaf()
    if lookup_list(s, lists) is not None:
        # a quoted value names its field by the words around it (merchant category, payee bank, memo ...)
        for pat, fact in STR_FIELDS:
            if re.search(pat, s):
                so = str_op(s, lists)
                if so:
                    return leaf(fact, *so)
    if re.search(r"average monthly|monthly average|avg", s):
        return num_leaf("event.customer.avg_monthly_out", s, lists)
    if re.search(r"days old|account (?:age|is|was|has been|opened)|opened", s) and re.search(r"days?", s) and re.search(r"account|opened", s) and not re.search(r"inactive|last active", s):
        return num_leaf("event.customer.account_age_days", s, lists)
    if re.search(r"last active|inactive|active .*days|days since the customer was last active|dormant", s) and re.search(r"days?", s):
        return num_leaf("event.customer.last_active_days", s, lists)
    if re.search(r"age band|\baged\b|age group|years old", s):
        return enum_leaf("event.customer.age_band", s, lists)
    if re.search(r"segment|elderly|student|salaried|business|expat|general customer|general segment", s) and not re.search(r"memo|merchant", s):
        return enum_leaf("event.customer.segment", s, lists)
    if re.search(r"\brail\b|sent (?:by|over|through|via|on)|over the|\b(?:npsb|beftn|rtgs)\b", s):
        return enum_leaf("event.rail", s, lists)
    if re.search(r"entry mode|online|point of sale|\bpos\b|in person|in-store", s) and not re.search(r"merchant sells", s):
        return enum_leaf("event.entry_mode", s, lists)
    if re.search(r"verdict", s):
        return enum_leaf("event.verdict", s, lists)
    if re.search(r"log-?in", s) and re.search(r"succeed|worked|successful|failed|fail\b|success", s):
        neg = bool(re.search(r"fail|not succe|not work|unsuccessful|did not|didn't|was not|wasn't", s))
        val = not neg
        if re.search(r"\bfalse\b", s):
            val = False
        if re.search(r"\btrue\b", s):
            val = True
        return bool_leaf("event.success", val, s, lists)
    if re.search(r"\bsuccess\b", s):
        val = not re.search(r"\bfalse\b|fail|not succ", s)
        return bool_leaf("event.success", val, s, lists)
    if re.search(r"reference|ref_seq|refers to|about the event", s):
        return num_leaf("event.ref_seq", s, lists)
    for pat, fact in STR_FIELDS:
        if re.search(pat, s):
            so = str_op(s, lists)
            if so:
                return leaf(fact, *so)
            if fact in ("event.card_id", "event.device_id", "event.merchant.id", "event.geo"):
                continue
            return undefined_leaf()
    if re.search(r"\bamount\b|taka", s) and re.search(r"\d|«l\d+»", s):
        return num_leaf("event.amount", s, lists)
    # event type: "it is a transfer", "the event is a card payment"
    for p, v in EVENT_TYPES:
        if re.search(p, s) and re.search(r"\bis\b|\bwas\b|it's|\bit is\b|event|a transfer|a card|a login", s):
            neg = bool(re.search(r"\bnot\b|other than|isn't", s))
            return leaf("event.type", "neq" if neg else "eq", v)
    # unknown phrase that looks like a comparison -> reads a missing fact
    if re.search(r"\d|«l\d+»|\bis\b|\bare\b|\bhas\b|\bhave\b|ormore|orless", s):
        return undefined_leaf()
    return None


# ----------------------------------------------------------------------------- entry points
def compile_rule_text(text: str) -> dict:
    t = norm(text)
    decision, reason, freeze, stop, rest = extract_outcome(t)
    if decision is None:
        decision = "APPROVE"
    if decision != "DECLINE":
        freeze = False
    cond = clean_condition(rest)
    cond, lists = protect(cond)
    toks = merge_incomplete(lex(cond))
    p = Parser(toks, lists)
    items, conn, _ = p.seq(0, None, None)
    if not items:
        when = {"all": [undefined_leaf()]}
    elif len(items) == 1:
        when = items[0]
    else:
        when = {"any" if conn == "OR" else "all": items}
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop}
