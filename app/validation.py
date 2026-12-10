import re
from datetime import date, datetime
from typing import NamedTuple


class EventError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status


def integer_at_least(minimum):
    return lambda value: type(value) is int and value >= minimum


def one_of(*values):
    return lambda value: isinstance(value, str) and value in values


def string(value):
    return isinstance(value, str)


def boolean(value):
    return type(value) is bool


def object_value(value):
    return isinstance(value, dict)


def array(value):
    return isinstance(value, list)


def timestamp(value):
    if not string(value) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+06:00", value
    ):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def calendar_date(value):
    if not string(value) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


class Field(NamedTuple):
    check: object
    nullable: bool = False
    optional: bool = False


def check_fields(value, fields):
    if not object_value(value):
        raise EventError("INVALID_FIELD")
    for name, field in fields.items():
        if name not in value:
            if field.optional:
                continue
            raise EventError("MISSING_FIELD")
        item = value[name]
        if item is None:
            if field.nullable:
                continue
            raise EventError("MISSING_FIELD")
        if not field.check(item):
            raise EventError("INVALID_FIELD")


POSITIVE = Field(integer_at_least(1))
NONNEGATIVE = Field(integer_at_least(0))
TEXT = Field(string)
TIMESTAMP = Field(timestamp)
OBJECT = Field(object_value)
ARRAY = Field(array)

ENVELOPE = {
    "session_id": TEXT, "seq": POSITIVE, "type": TEXT,
    "ts": TIMESTAMP, "received_at": TIMESTAMP,
}
CUSTOMER = {
    "id": TEXT, "segment": Field(one_of(
        "STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"
    )),
    "age_band": Field(one_of("18-25", "26-35", "36-45", "46-59", "60+")),
    "account_age_days": NONNEGATIVE, "last_active_days": NONNEGATIVE,
    "avg_monthly_out": NONNEGATIVE, "home_geo": TEXT,
}
BENEFICIARY = {"account_id": TEXT, "bank": TEXT, "name": TEXT}
COUNTERPARTY = {**BENEFICIARY, "first_seen": Field(calendar_date, nullable=True)}
MERCHANT = {"id": TEXT, "category": TEXT, "country": TEXT}
CONFIG = {
    "night_start": TIMESTAMP, "night_end": TIMESTAMP,
    "hold_capacity_per_hour": NONNEGATIVE, "gap_timeout_ms": POSITIVE,
    "accounts": ARRAY, "rules": OBJECT,
}
ACCOUNT = {"account_id": TEXT, "customer_id": TEXT, "balance": NONNEGATIVE}
MONEY = {"customer": OBJECT, "account_id": TEXT, "amount": POSITIVE}
MEMO = Field(string, nullable=True, optional=True)

EVENTS = {
    "SESSION_START": {"config": OBJECT},
    "SESSION_END": {},
    "RULES_UPDATE": {"rules": OBJECT},
    "ANALYST_VERDICT": {"ref_seq": POSITIVE, "verdict": Field(one_of("FRAUD", "LEGIT"))},
    "BENEFICIARY_ADD": {"customer": OBJECT, "beneficiary": OBJECT},
    "DEVICE_CHANGE": {"customer": OBJECT, "old_device_id": TEXT, "new_device_id": TEXT},
    "LOGIN": {"customer": OBJECT, "device_id": TEXT, "geo": TEXT, "success": Field(boolean)},
    "PASSWORD_RESET": {"customer": OBJECT, "device_id": TEXT, "method": TEXT},
    "SIM_SWAP": {"customer": OBJECT},
    "BILL_PAY": {**MONEY, "biller_category": TEXT},
    "CARD_TXN": {**MONEY, "card_id": TEXT, "merchant": OBJECT,
                 "entry_mode": Field(one_of("ONLINE", "POS"))},
    "MFS_CASHOUT": {**MONEY, "agent_id": TEXT, "geo": TEXT, "memo": MEMO},
    "REMITTANCE_IN": {**MONEY, "source_country": TEXT},
    "SALARY_CREDIT": {**MONEY, "source": TEXT},
    "TRANSFER": {**MONEY, "rail": Field(one_of("NPSB", "BEFTN", "RTGS", "INTERNAL")),
                 "device_id": TEXT, "geo": TEXT, "counterparty": OBJECT, "memo": MEMO},
}
BLOCKS = {
    "customer": CUSTOMER, "beneficiary": BENEFICIARY,
    "counterparty": COUNTERPARTY, "merchant": MERCHANT,
}
MONEY_IN = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})
MONEY_TYPES = frozenset(kind for kind, fields in EVENTS.items() if "amount" in fields)


def internal_recipient(event):
    if event["type"] == "TRANSFER" and event["rail"] == "INTERNAL":
        return event["counterparty"]["account_id"]
    return None


def validate_event(event):
    check_fields(event, ENVELOPE)
    kind = event["type"]
    if kind not in EVENTS:
        raise EventError("UNKNOWN_TYPE")
    if event["received_at"] < event["ts"]:
        raise EventError("INVALID_FIELD")

    fields = EVENTS[kind]
    check_fields(event, fields)
    for name, schema in BLOCKS.items():
        if name in fields:
            check_fields(event[name], schema)

    if kind == "SESSION_START":
        validate_start(event)


def validate_start(event):
    config = event["config"]
    check_fields(config, CONFIG)
    if event["seq"] != 1 or config["night_end"] <= config["night_start"]:
        raise EventError("INVALID_FIELD")
    account_ids = set()
    customer_ids = set()
    for account in config["accounts"]:
        check_fields(account, ACCOUNT)
        account_id = account["account_id"]
        customer_id = account["customer_id"]
        if account_id in account_ids or customer_id in customer_ids:
            raise EventError("INVALID_FIELD")
        account_ids.add(account_id)
        customer_ids.add(customer_id)


def validate_accounts(event, owners):
    if event["type"] not in MONEY_TYPES:
        return
    account = event["account_id"]
    recipient = internal_recipient(event)
    if account not in owners or (recipient is not None and recipient not in owners):
        raise EventError("UNKNOWN_ACCOUNT")
    if owners[account] != event["customer"]["id"] or recipient == account:
        raise EventError("INVALID_FIELD")
