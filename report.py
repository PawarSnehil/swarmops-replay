"""Render a self-contained, shareable report. Ticket text is always escaped."""

from html import escape
from pathlib import Path
from string import Template

LABELS = {
    "correct": "Exact", "reads": "Tool reads", "rounds": "Read rounds", "reviews": "Reviews",
    "attempts": "Attempts", "writes": "Writes", "duplicates": "Duplicates",
    "unexpected_writes": "Unexpected",
}


def metric_row(name, summary):
    cells = []
    for key in LABELS:
        value = summary[key]
        if key == "correct":
            value = f"{value}/{summary['labeled']}"
        if not summary["labeled"] and key in ("correct", "unexpected_writes"):
            value = "—"
        cells.append(f"<td>{value}</td>")
    return f"<tr><th scope='row'>{name.title()}</th>{''.join(cells)}</tr>"


def timeline(name, result):
    events = "".join(f"<li>{escape(event)}</li>" for event in result["events"])
    reads, rounds = len(result["reads"]), result["rounds"]
    read_count = "1 read" if reads == 1 else f"{reads} reads"
    round_count = "1 round" if rounds == 1 else f"{rounds} rounds"
    return f"""<section>
        <h3>{name.title()} <small>{read_count} · {round_count}</small></h3>
        <ol>{events}<li><b>{escape(result['action'])}</b> · {escape(result['reason'])}</li></ol>
        <footer>Write attempts <b>{result['attempts']}</b> &nbsp; Recorded <b>{result['writes']}</b></footer>
    </section>"""


def details(record, expanded):
    ticket = record["ticket"]
    batch, routed = record["batch"], record["routed"]
    status = "match" if batch["correct"] and routed["correct"] else "miss"
    expected = f"{ticket['expected']} · {ticket['reason']}"
    if not ticket["expected"]:
        status, expected = "unscored", "No label"
    saved = len(batch["reads"]) - len(routed["reads"])
    retried = max(batch["attempts"], routed["attempts"]) > 1
    tags = [status, "saved" if saved > 0 else "", "retry" if retried else ""]
    savings = f"−{saved} read" + ("s" if saved > 1 else "")
    label = "Retry" if retried else savings if saved else ""
    return f"""<details data-tags="{' '.join(tags)}" {'open' if expanded else ''}>
      <summary>
        <span class="id">{escape(ticket['order'])}</span>
        <span class="msg">{escape(ticket['message'])}</span>
        <span class="hint">{label}</span>
        <span class="pill {status}">{status.title()}</span><i></i>
      </summary>
      <div class="body">
        <div class="facts">
          <div><small>Ticket</small>{escape(ticket['id'])}</div>
          <div><small>Routing</small>{escape(record['router'])} → {escape(record['intent'])}</div>
          <div><small>Simulated fault</small>{escape(ticket['fault'] or 'None')}</div>
          <div><small>Expected</small>{escape(expected)}</div>
        </div>
        <div class="paths">{timeline('batch', batch)}{timeline('routed', routed)}</div>
      </div>
    </details>"""


def save(data, path):
    template = Template(Path(__file__).with_name("report.html.in").read_text(encoding="utf-8"))
    # Put the retry first so the opening comparison shows both write attempts.
    records = sorted(data["records"], key=lambda r: r["ticket"]["id"] != "lost-receipt")
    html = template.substitute(
        router=escape(data["router"]),
        headers="".join(f"<th scope='col'>{label}</th>" for label in LABELS.values()),
        metrics="".join(metric_row(k, v) for k, v in data["summary"].items()),
        tickets="".join(details(record, i == 0) for i, record in enumerate(records)),
        count=len(records),
    )
    path.write_text(html, encoding="utf-8")
