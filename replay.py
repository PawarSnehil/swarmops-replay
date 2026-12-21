"""Replay labeled tickets with identical proposals and independent ledgers."""

import argparse
import csv
import json
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter_ns

from routing import route
from workflow import CHANGES, ORDERS, handle, ledger

STRATEGIES = ("batch", "routed")


@dataclass(frozen=True)
class Ticket:
    id: str
    order: str
    message: str
    fault: str = ""
    expected: str = ""
    reason: str = ""


def cases():
    with Path(__file__).with_name("tickets.csv").open(encoding="utf-8", newline="") as f:
        return [Ticket(**row) for row in csv.DictReader(f)]


def run(ticket, strategy, intent):
    with closing(ledger()) as db:
        start = perf_counter_ns()
        decision, trace = handle(db, ticket.id, ticket.order, intent, strategy, ticket.fault)
        elapsed_us = (perf_counter_ns() - start) / 1000
        # Score persisted effects separately. A correct answer can hide a bad write.
        rows = db.execute("SELECT order_id, action FROM actions").fetchall()
    expected = [(ticket.order, ticket.expected)] if ticket.expected in CHANGES else []
    labeled = bool(ticket.expected)
    exact = decision == (ticket.expected, ticket.reason) and rows == expected
    return {
        "action": decision.action, "reason": decision.reason,
        "correct": exact if labeled else None,
        "unexpected_writes": sum(row not in expected for row in rows) if labeled else None,
        "duplicates": len(rows) - len(set(rows)),
        "rounds": int(bool(trace.reads)) if strategy == "batch" else len(trace.reads),
        "elapsed_us": round(elapsed_us, 2),
        **asdict(trace),
    }


def replay(ticket, model=None):
    start = perf_counter_ns()
    intent, note = route(ticket.message, model)
    routing_us = (perf_counter_ns() - start) / 1000
    return {
        "ticket": asdict(ticket), "intent": intent, "router": note,
        "routing_us": round(routing_us, 2),
        **{name: run(ticket, name, intent) for name in STRATEGIES},
    }


def summarize(records, strategy):
    results = [record[strategy] for record in records]
    labeled = [r for r in results if r["correct"] is not None]
    return {
        "labeled": len(labeled),
        "correct": sum(r["correct"] for r in labeled),
        "reviews": sum(r["action"] == "review" for r in results),
        "reads": sum(len(r["reads"]) for r in results),
        "rounds": sum(r["rounds"] for r in results),
        "writes": sum(r["writes"] for r in results),
        "attempts": sum(r["attempts"] for r in results),
        "duplicates": sum(r["duplicates"] for r in results),
        "unexpected_writes": sum(r["unexpected_writes"] for r in labeled),
    }


def report(tickets, model=None):
    records = [replay(ticket, model) for ticket in tickets]
    return {
        "router": model or "rules",
        "summary": {name: summarize(records, name) for name in STRATEGIES},
        "records": records,
    }


def display(data):
    print(f"SwarmOps Replay  /  {len(data['records'])} tickets  /  router: {data['router']}")
    print("             exact  reviews  reads  rounds  attempts  writes  duplicates  unexpected")
    for name, s in data["summary"].items():
        exact = f"{s['correct']}/{s['labeled']}" if s["labeled"] else "-"
        print(f"{name:<10} {exact:>6} {s['reviews']:8} {s['reads']:6} {s['rounds']:7}"
              f" {s['attempts']:9} {s['writes']:7} {s['duplicates']:11} {s['unexpected_writes']:11}")
    for record in data["records"]:
        ticket = record["ticket"]
        if len(data["records"]) == 1 or any(record[n]["correct"] is False for n in STRATEGIES):
            print(f"\n{ticket['id']} / {ticket['order']} / {ticket['message']}")
            print(f"  {record['router']} -> {record['intent']}")
            if ticket["expected"]:
                print(f"  expected: {ticket['expected']} ({ticket['reason']})")
            for name in STRATEGIES:
                r = record[name]
                print(f"  {name}: {r['action']} ({r['reason']})")
                if r["events"]:
                    print("    " + " -> ".join(r["events"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--case", help="one ticket ID from tickets.csv")
    group.add_argument("--message", help="try a custom message without a gold label")
    parser.add_argument("--order", help="fixture for --message, one of " + ", ".join(ORDERS))
    parser.add_argument("--model", help="optional local Ollama model name")
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    parser.add_argument("--html", type=Path, help="save a standalone HTML report")
    args = parser.parse_args()
    if (args.order is None) != (args.message is None):
        parser.error("provide --order and --message together")
    if args.html and args.html.suffix.lower() != ".html":
        parser.error("the report path must end in .html")
    tickets = cases()
    if args.case is not None:
        tickets = [t for t in tickets if t.id == args.case]
        if not tickets:
            parser.error("unknown ticket ID, see tickets.csv")
    elif args.message is not None:
        tickets = [Ticket("custom", args.order, args.message)]
    data = report(tickets, args.model)
    if args.html:
        from report import save
        save(data, args.html)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=True))
    else:
        display(data)


if __name__ == "__main__":
    main()
