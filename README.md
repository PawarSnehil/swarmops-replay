# SwarmOps Replay

A customer asks for a refund. The shop records it, but the confirmation never
arrives. What should a support agent do on its second attempt?

This small Python simulator makes the retry visible. It also tests a separate
question about agent design. How many tool calls can we avoid by checking the
order before asking for payment and inventory details?

## Try it

Use Python 3.11 or later. The default run needs no accounts, keys, environment
variables, package installs or network access. All orders are fictional.

```sh
python replay.py --html report.html
```

Open `report.html` in a browser. The first ticket shows two write attempts
and one refund. Select **Misses** for the requests the router misunderstood.
The report works offline and includes the text of the requests.

```sh
python replay.py --case lost-receipt
python replay.py --case expired-stock-down --json
python replay.py --order A16 --message "Please replace my item."
python -m unittest -v
```

## What the replay found

These are the results of the default rule-based router on the 29 hand-written
[tickets](tickets.csv). Both strategies receive the same intent proposal. Each
gets a separate copy of the simulated shop's action log.

| Strategy | Exact | Sent to review | Tool reads | Estimated read rounds | Write attempts | Changes recorded |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Batch | 27/29 | 17 | 44 | 21 | 5 | 4 |
| Routed | 27/29 | 17 | 34 | 34 | 5 | 4 |

**Ten fewer reads cost thirteen extra rounds.** Batch plans all reads for
the proposed intent together. Routed asks a fulfillment or aftercare handler
to fetch the next fact only if needed. An expired replacement request takes
one read in routed mode, even during an inventory outage. A valid replacement
takes three reads either way.

A round assumes independent batch reads could run in parallel. The simulator
executes local lookups. Its JSON timings cover routing and local execution
separately in microseconds. Actual service latency would depend on network
delays and the slowest dependency in each round.

An exact result requires the expected action, reason and recorded changes.
Neither strategy recorded duplicate or unexpected changes. Of the 17 reviews,
15 were expected. Two paraphrases slipped through the narrow grammar.

- “Any news on my shipment?” should have returned the shipping status.
- “Please send another one in its place.” should have started a replacement.

This is a regression suite with known cases. A useful next experiment would
use a separate set of unseen paraphrases and measure incorrect actions and
unnecessary reviews independently.

## How decisions work

1. [Routing](routing.py) reads only the message. The caller supplies the order
   ID separately. The default grammar recognizes four intents and defers
   ambiguous requests to a reviewer.
2. [Policy](workflow.py) allows cancellation during packing. Refunds and
   replacements require delivery within the past 14 days, inclusive. Changes
   require settled payment. Replacements also need stock. A missing required
   fact triggers review. The two strategies share this policy.
3. The executor writes a receipt to SQLite. The request ID identifies a retry.
   A second constraint allows one remedy per order. A lost receipt causes one
   retry with the same ID. Conflicting actions go to review.
4. [Evaluation](replay.py) checks the receipt rows against the labels after
   the decision. The [tests](test_replay.py) also compare the two strategies
   across 225 combinations of fixture, intent and fault.

Each scenario starts with a new in-memory database. The receipt protects a
single simulated transaction. A real shop would need durable recovery and
an idempotency key accepted by its payment provider.

## Optional local model

If you already run Ollama locally, replace `your-local-model` with an installed
model that supports [structured outputs](https://docs.ollama.com/capabilities/structured-outputs).

```sh
python replay.py --case whereabouts --model your-local-model --json
```

The client calls the local chat endpoint at `127.0.0.1:11434` once per ticket.
It requests a single intent using a JSON schema. Only a read-only tracking
lookup can override an unrecognized phrase. A change requires agreement with
the deterministic grammar and must still pass policy. Timeouts and invalid
responses go to review and receive no credit on the labeled cases.

The model has no access to tools, labels or the order snapshot. This design
uses a single optional model call and deterministic specialists. The offline
tests simulate the model's responses. The table above measures only the
default router.

## Project credit

The e-commerce coordination idea comes from the
[SwarmOps team project](https://github.com/damon1104/swarm_ops_project).
This independent implementation focuses on tool use, replay and recovery.
It uses original code and synthetic fixtures.
