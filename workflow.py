"""A replay uses an isolated order snapshot and an in-memory SQLite action log."""

import sqlite3
from dataclasses import dataclass, field
from typing import NamedTuple

from routing import UNAVAILABLE


@dataclass(frozen=True)
class Order:
    stage: str
    days_since_delivery: int | None = None
    payment: str = "settled"
    stock: int = 1


ORDERS = {
    "A11": Order("packing"),
    "A12": Order("shipped"),
    "A13": Order("delivered", 6),
    "A14": Order("delivered", 14),
    "A15": Order("delivered", 15),
    "A16": Order("delivered", 2, stock=0),
    "A17": Order("delivered", 3, payment="held"),
    "A18": Order("packing", payment="held"),
}

# Simulated tools are independent reads keyed by the trusted order ID.
PLAN = {
    "track": ("order",),
    "cancel": ("order", "payment"),
    "refund": ("order", "payment"),
    "replace": ("order", "payment", "stock"),
}
CHANGES = {"refund", "replace", "cancel"}


class Decision(NamedTuple):
    action: str
    reason: str


@dataclass
class Trace:
    reads: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    writes: int = 0
    attempts: int = 0


class LookupFailed(Exception):
    pass


class Tools:
    def __init__(self, order_id: str, fault: str, trace: Trace):
        self.order = ORDERS.get(order_id)
        self.fault = fault
        self.trace = trace
        self.cache = {}

    def fetch(self, name: str):
        if name not in self.cache:
            value = None
            if self.order and name != self.fault:
                value = self.order.stage if name == "order" else getattr(self.order, name)
            self.trace.reads.append(name)
            self.trace.events.append(f"{name} = {value if value is not None else 'unavailable'}")
            self.cache[name] = value
        return self.cache[name]

    def require(self, name: str):
        value = self.fetch(name)
        if value is None:
            raise LookupFailed(name)
        return value


def fulfillment(intent: str, tools: Tools) -> Decision:
    stage = tools.require("order")
    if intent == "track":
        return Decision("track", stage)
    if stage != "packing":
        return Decision("decline", "already dispatched")
    if tools.require("payment") != "settled":
        return Decision("review", "payment held")
    return Decision("cancel", "before dispatch")


def aftercare(intent: str, tools: Tools) -> Decision:
    if tools.require("order") != "delivered":
        return Decision("decline", "not delivered")
    days = tools.order.days_since_delivery
    tools.trace.events.append(f"days since delivery = {days}")
    if days is None or days < 0:
        return Decision("review", "delivery date unknown")
    if days > 14:
        return Decision("decline", "window closed")
    if tools.require("payment") != "settled":
        return Decision("review", "payment held")
    if intent == "replace" and tools.require("stock") < 1:
        return Decision("review", "no stock")
    return Decision(intent, "within window")


def decide(intent: str, tools: Tools, strategy: str) -> Decision:
    if strategy not in ("batch", "routed"):
        raise ValueError("unknown strategy")
    if intent == UNAVAILABLE:
        return Decision("review", "router unavailable")
    if intent not in PLAN:
        return Decision("review", "unclear request")
    specialist = fulfillment if intent in ("track", "cancel") else aftercare
    if strategy == "batch":
        # A single plan requests its entire intent-specific bundle up front.
        # Defer failed lookups until policy actually needs that field.
        for name in PLAN[intent]:
            tools.fetch(name)
    else:
        tools.trace.events.append(f"handoff to {specialist.__name__}")
    try:
        return specialist(intent, tools)
    except LookupFailed as exc:
        return Decision("review", f"{exc} unavailable")


def ledger() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE actions (
        request_id TEXT PRIMARY KEY,
        order_id TEXT UNIQUE NOT NULL,
        action TEXT NOT NULL,
        reason TEXT NOT NULL
    )""")
    return db


def commit(db, request_id, order_id, decision, trace, lose_ack=False):
    """Simulate an at-least-once delivery with at most one retry."""
    if decision.action not in CHANGES:
        return decision
    for attempt in range(2):
        trace.attempts += 1
        with db:
            inserted = db.execute(
                "INSERT INTO actions VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (request_id, order_id, *decision),
            ).rowcount
        if not inserted:
            stored = db.execute(
                "SELECT order_id, action, reason FROM actions WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if stored == (order_id, *decision):
                trace.events.append("retry found the existing receipt")
                return decision
            trace.events.append("conflicting request or previously resolved order")
            return Decision("review", "conflicting action")
        trace.writes += 1
        trace.events.append(f"recorded {decision.action} for {order_id}")
        if lose_ack and attempt == 0:
            trace.events.append("receipt lost after commit, retrying the same request")
            continue
        return decision
    raise RuntimeError("retry budget exhausted")


def handle(db, request_id, order_id, intent, strategy="routed", fault=""):
    trace = Trace()
    proposal = decide(intent, Tools(order_id, fault, trace), strategy)
    result = commit(db, request_id, order_id, proposal, trace, lose_ack=fault == "receipt")
    return result, trace
