"""Feature table (keyword table §2) + history + built-in facts. Person A."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

DHAKA = timezone(timedelta(hours=6))

OUT4 = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})
MONEY_OUT = OUT4


@dataclass(frozen=True)
class Feat:
    name: str
    agg: str                    # count | sum | max | distinct | mins_since | last
    types: frozenset
    key: str                    # account | customer | card | device | payee
    window: Optional[int] = None
    incl: bool = False
    filt: Optional[str] = None  # fail | big | small | newpayee
    field: Optional[str] = None  # field for max/distinct/last (dotted path in event)


def F(name, agg, types, key, window=None, incl=False, filt=None, field=None):
    return Feat(name, agg, frozenset(types), key, window, incl, filt, field)


FEATURES: dict[str, Feat] = {}


def _add(f: Feat):
    FEATURES[f.name] = f


_add(F("f.agents_90m", "distinct", {"MFS_CASHOUT"}, "account", 90, True, None, "agent_id"))
_add(F("f.bills_20m", "count", {"BILL_PAY"}, "account", 20))
_add(F("f.card_30m", "count", {"CARD_TXN"}, "card", 30))
_add(F("f.card_cnt_5m", "count", {"CARD_TXN"}, "card", 5))
_add(F("f.card_count_10m", "count", {"CARD_TXN"}, "card", 10))
_add(F("f.card_max_120m", "max", {"CARD_TXN"}, "card", 120, True, None, "amount"))
_add(F("f.card_max_30m", "max", {"CARD_TXN"}, "card", 30, False, None, "amount"))
_add(F("f.card_txn_15m", "count", {"CARD_TXN"}, "card", 15))
_add(F("f.cash_count_60m", "count", {"MFS_CASHOUT"}, "customer", 60))
_add(F("f.cash_max_45m", "max", {"MFS_CASHOUT"}, "account", 45, False, None, "amount"))
_add(F("f.cashouts_10m", "count", {"MFS_CASHOUT"}, "account", 10))
_add(F("f.cp_senders_30m", "distinct", {"TRANSFER"}, "payee", 30, True, None, "account_id"))
_add(F("f.cust_amt_60m", "sum", {"TRANSFER", "LOGIN"}, "customer", 60, False, None, "amount"))
_add(F("f.dev_big_60m", "count", {"TRANSFER", "MFS_CASHOUT"}, "device", 60, False, "big"))
_add(F("f.dev_fail_30m", "count", {"LOGIN"}, "device", 30, False, "fail"))
_add(F("f.dev_people_60m", "distinct", {"LOGIN", "TRANSFER"}, "device", 60, False, None, "customer.id"))
_add(F("f.devices_60m", "distinct", {"LOGIN"}, "customer", 60, False, None, "device_id"))
_add(F("f.failed_25m", "count", {"LOGIN"}, "customer", 25, False, "fail"))
for _n in (20, 30, 45, 60):
    _add(F(f"f.failed_logins_{_n}m", "count", {"LOGIN"}, "customer", _n, False, "fail"))
_add(F("f.last_memo", "last", {"TRANSFER"}, "account", None, False, None, "memo"))
_add(F("f.last_out_memo", "last", {"TRANSFER", "MFS_CASHOUT"}, "account", None, False, None, "memo"))
_add(F("f.last_reset_method", "last", {"PASSWORD_RESET"}, "customer", None, False, None, "method"))
_add(F("f.mins_since_device_change", "mins_since", {"DEVICE_CHANGE"}, "customer"))
_add(F("f.mins_since_fail", "mins_since", {"LOGIN"}, "customer", None, False, "fail"))
_add(F("f.mins_since_login", "mins_since", {"LOGIN"}, "customer", None, False, "ok"))
_add(F("f.mins_since_out", "mins_since", OUT4, "account"))
_add(F("f.mins_since_reset", "mins_since", {"PASSWORD_RESET"}, "customer"))
_add(F("f.mins_since_sim_swap", "mins_since", {"SIM_SWAP"}, "customer"))
_add(F("f.new_device", "last", {"DEVICE_CHANGE"}, "customer", None, False, None, "new_device_id"))
_add(F("f.out_cnt_60m", "count", OUT4, "account", 60))
for _n in (10, 15, 20, 25, 30):
    _add(F(f"f.out_count_{_n}m", "count", OUT4, "account", _n))
_add(F("f.out_new_sum_90m", "sum", {"TRANSFER"}, "account", 90, False, "newpayee", "amount"))
_add(F("f.out_sum_30m_inc", "sum", OUT4, "account", 30, True, None, "amount"))
for _n in (15, 30, 60, 90):
    _add(F(f"f.out_sum_{_n}m", "sum", OUT4, "account", _n, False, None, "amount"))
_add(F("f.payers_60m", "distinct", {"TRANSFER"}, "payee", 60, False, None, "account_id"))
_add(F("f.senders_15m", "distinct", {"TRANSFER"}, "payee", 15, True, None, "account_id"))
_add(F("f.senders_to_cp_60m", "distinct", {"TRANSFER"}, "payee", 60, True, None, "account_id"))
_add(F("f.small_card_10m", "count", {"CARD_TXN"}, "card", 10, False, "small"))
_add(F("f.tr_max_60m", "max", {"TRANSFER"}, "account", 60, False, None, "amount"))

BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}


def getp(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
        if cur is None:
            return None
    return cur


_KEYPATH = {
    "account": "account_id",
    "customer": "customer.id",
    "card": "card_id",
    "device": "device_id",
    "payee": "counterparty.account_id",
}

_ts_cache: dict[str, int] = {}


def parse_ts(s: str) -> int:
    v = _ts_cache.get(s)
    if v is None:
        v = int(datetime.fromisoformat(s).timestamp())
        if len(_ts_cache) > 200000:
            _ts_cache.clear()
        _ts_cache[s] = v
    return v


def dhaka_dt(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(DHAKA)


def _passes(f: Feat, ev: dict) -> bool:
    if f.filt is None:
        return True
    if f.filt == "fail":
        return ev.get("success") is False
    if f.filt == "ok":
        return ev.get("success") is True
    if f.filt == "big":
        a = ev.get("amount")
        return isinstance(a, int) and not isinstance(a, bool) and a >= 10000
    if f.filt == "small":
        a = ev.get("amount")
        return isinstance(a, int) and not isinstance(a, bool) and a <= 100
    if f.filt == "newpayee":
        cp = ev.get("counterparty")
        return isinstance(cp, dict) and cp.get("first_seen") is None
    return True


def _dkey(v):
    return (type(v).__name__, v)


class History:
    def __init__(self) -> None:
        self.items: list[tuple[int, dict]] = []

    def add(self, ev: dict) -> None:
        try:
            t = parse_ts(ev["ts"])
        except Exception:
            return
        self.items.append((t, ev))

    # ---- features
    def compute(self, f: Feat, cur: dict) -> Any:
        keypath = _KEYPATH[f.key]
        kv = getp(cur, keypath)
        if kv is None:
            return None
        try:
            t0 = parse_ts(cur["ts"])
        except Exception:
            return None

        def cands():
            for t, ev in self.items:
                if ev.get("type") in f.types and getp(ev, keypath) == kv and _passes(f, ev):
                    yield t, ev

        if f.agg == "mins_since":
            best = None
            for t, ev in cands():
                if best is None or t >= best:
                    best = t
            return None if best is None else (t0 - best) // 60
        if f.agg == "last":
            best = None
            for t, ev in self.items:  # items are in seq order -> latest is last
                if ev.get("type") in f.types and getp(ev, keypath) == kv and _passes(f, ev):
                    best = ev
            if best is None:
                return None
            return getp(best, f.field)
        lo = t0 - f.window * 60
        pool = [ev for t, ev in cands() if lo <= t <= t0]
        if f.incl and cur.get("type") in f.types and _passes(f, cur):
            pool.append(cur)
        if f.agg == "count":
            return len(pool)
        if f.agg == "sum":
            s = 0
            for ev in pool:
                a = getp(ev, f.field)
                if isinstance(a, int) and not isinstance(a, bool):
                    s += a
            return s
        if f.agg == "max":
            vals = [getp(ev, f.field) for ev in pool]
            vals = [v for v in vals if isinstance(v, int) and not isinstance(v, bool)]
            return max(vals) if vals else None
        if f.agg == "distinct":
            vals = {_dkey(getp(ev, f.field)) for ev in pool if getp(ev, f.field) is not None}
            return len(vals)
        return None

    # ---- built-ins
    def builtin(self, name: str, cur: dict, balance: int, confirmed: set) -> Any:
        typ = cur.get("type")
        money_out = typ in MONEY_OUT
        if name == "account.balance":
            return balance if money_out else None
        if name == "txn.hour":
            if not money_out:
                return None
            try:
                return dhaka_dt(cur["ts"]).hour
            except Exception:
                return None
        if name == "txn.geo_is_home":
            if not money_out or cur.get("geo") is None:
                return None
            home = getp(cur, "customer.home_geo")
            if home is None:
                return None
            return cur.get("geo") == home
        if name == "txn.amount_pct_of_monthly_avg":
            if not money_out:
                return None
            a = cur.get("amount")
            avg = getp(cur, "customer.avg_monthly_out")
            if not isinstance(a, int) or not isinstance(avg, int):
                return None
            return (a * 100) // max(1, avg)
        cp = cur.get("counterparty") if typ == "TRANSFER" else None
        if name == "counterparty.is_new":
            if not isinstance(cp, dict):
                return None
            return cp.get("first_seen") is None
        if name == "counterparty.first_seen_days":
            if not isinstance(cp, dict) or cp.get("first_seen") is None:
                return None
            try:
                d0 = datetime.strptime(cp["first_seen"], "%Y-%m-%d").date()
                return (dhaka_dt(cur["ts"]).date() - d0).days
            except Exception:
                return None
        if name == "counterparty.confirmed_fraud":
            if not isinstance(cp, dict):
                return None
            return cp.get("account_id") in confirmed
        if name == "counterparty.mins_since_beneficiary_add":
            if not isinstance(cp, dict):
                return None
            cid = getp(cur, "customer.id")
            pay = cp.get("account_id")
            best = None
            for t, ev in self.items:
                if ev.get("type") == "BENEFICIARY_ADD" and getp(ev, "customer.id") == cid \
                        and getp(ev, "beneficiary.account_id") == pay:
                    best = t if best is None or t >= best else best
            if best is None:
                return None
            return (parse_ts(cur["ts"]) - best) // 60
        return None
