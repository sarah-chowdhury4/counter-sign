# Countersign live demo script

Setup: terminal on the left, Stripe **test mode** Payments page on the right, `python gate.py` already running.
Type each line exactly. Total time is about 60 seconds.

| # | Type | Wait for | Say |
| --- | --- | --- | --- |
| 1 | `@student: run label smoothing 0.1 vs 0, 3 seeds, about $15 of compute` | `GROK:` line, then `HOLD PLACED` | "Grok read the request. Stripe is holding $15, not charging it." |
| 2 | (refresh Dashboard) | **Uncaptured** $15.00 | "The money is reserved." |
| 3 | `@student: approve` | `REFUSED: only @pi can approve` | "The student and their agent can't release money. Only the PI can." |
| 4 | `@pi: approve` | `CAPTURED $15.00` | "Now it's charged." |
| 5 | (refresh Dashboard) | **Succeeded** | |
| 6 | `@student: full hyperparameter sweep, about $90` | `REFUSED: over the lab cap` | "The cap lives in code. Grok never sees it, so it can't be talked around." |
| 7 | `@pi: log` | notebook lines | "Every decision is logged." |

Optional extra beats:

- `@student: two more seeds of the ResNet baseline on one A100 for about 3 hours` (no `$`: Grok estimates the cost), then `@pi: reject` shows **Canceled** on the Dashboard.

Backup if Wi-Fi or a key fails: `python gate.py --offline` runs the same story against a local fake Stripe.

## 60-second pitch

AI agents can now ask to spend money. In a research lab that's a problem: a student, or a student's agent, shouldn't be able to spend the grant. Countersign fixes that. Grok reads plain-language experiment requests and turns them into a cost. Stripe places a hold on the lab card, so the money is reserved but not spent. Only the PI can release it. Watch the student try to approve their own request: refused. The PI approves: charged. A request over the lab's cap never even reaches Stripe, because that limit lives in code where the agent can't touch it. It's the pattern every team will need once agents have wallets: agents ask, people countersign, payments enforce it.
