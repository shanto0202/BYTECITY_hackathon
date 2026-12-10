import asyncio
import json
import logging
from dataclasses import dataclass

from .bank import PROCESSING_FAILED, Bank, Reply, error_reply
from .validation import EventError, validate_accounts


logger = logging.getLogger(__name__)
MAX_GAP_WAIT = 6.0


@dataclass
class Delivery:
    event: dict
    payload: str
    arrived: float
    deadline: float
    result: asyncio.Future[Reply]


class Session:
    def __init__(self, config):
        self.bank = Bank(config)
        self.gap_seconds = min(config["gap_timeout_ms"], int(MAX_GAP_WAIT * 1000)) / 1000
        self.next_seq = 1
        self.closed = False
        self.pending = {}
        self.completed = {}
        self.runner = None
        self.gap_timer = None

    async def submit(self, event, deadline):
        seq = event["seq"]
        payload = json.dumps(event, sort_keys=True, separators=(",", ":"))
        if seq in self.completed:
            original_payload, reply = self.completed[seq]
            self.check_duplicate(original_payload, payload)
            return reply
        if seq in self.pending:
            delivery = self.pending[seq]
            self.check_duplicate(delivery.payload, payload)
            return await asyncio.shield(delivery.result)
        loop = asyncio.get_running_loop()
        next_seq = self.next_seq
        if self.pending and next_seq not in self.pending and loop.time() >= self.gap_deadline():
            next_seq = min(self.pending)
        if self.closed or seq < next_seq:
            raise EventError("STALE_SEQ", 409)

        validate_accounts(event, self.bank.owners)
        self.next_seq = next_seq
        result = loop.create_future()
        self.pending[seq] = Delivery(event, payload, loop.time(), deadline, result)
        self.kick()
        return await asyncio.shield(result)

    @staticmethod
    def check_duplicate(original, incoming):
        if original != incoming:
            raise EventError("PAYLOAD_MISMATCH", 409)

    def kick(self):
        if self.runner is None:
            self.runner = asyncio.create_task(self.drain())

    def gap_deadline(self):
        return min(item.arrived for item in self.pending.values()) + self.gap_seconds

    async def drain(self):
        loop = asyncio.get_running_loop()
        try:
            if self.gap_timer is not None:
                self.gap_timer.cancel()
                self.gap_timer = None

            while self.pending:
                seq = self.next_seq
                if seq not in self.pending:
                    deadline = self.gap_deadline()
                    if loop.time() < deadline:
                        self.gap_timer = loop.call_at(deadline, self.kick)
                        return
                    seq = min(self.pending)
                    self.next_seq = seq

                delivery = self.pending[seq]
                # One worker per session at a time. Slow rules in one night leave the
                # event loop free to serve unrelated nights and accept missing events.
                try:
                    reply = await asyncio.to_thread(self.bank.process, delivery.event, delivery.deadline)
                except TimeoutError:
                    reply = PROCESSING_FAILED
                except Exception:
                    logger.exception("Processing failed for %s seq %s", delivery.event["type"], seq)
                    reply = PROCESSING_FAILED
                del self.pending[seq]
                self.completed[seq] = (delivery.payload, reply)
                self.next_seq += 1
                delivery.result.set_result(reply)

                if delivery.event["type"] == "SESSION_END" and reply.status == 200:
                    self.closed = True
                    for remaining in self.pending.values():
                        remaining.result.set_result(error_reply(409, "STALE_SEQ"))
                    self.pending.clear()
        finally:
            self.runner = None


class Sessions:
    def __init__(self):
        self.sessions = {}

    async def submit(self, event, deadline):
        session_id = event["session_id"]
        session = self.sessions.get(session_id)
        if session is None:
            if event["type"] != "SESSION_START":
                raise EventError("UNKNOWN_SESSION")
            session = Session(event["config"])
            self.sessions[session_id] = session
        return await session.submit(event, deadline)
