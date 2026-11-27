# Countersign live demo script

Visual walkthrough, no keys and no Python: open [index.html](index.html) in a browser.

- Windows: `start demo\index.html`
- macOS: `open demo/index.html`
- Linux: `xdg-open demo/index.html`

That page replays the story below. It does not call Grok or Stripe.

Setup for the live run: terminal on the left, Stripe **test mode** Payments page on the right, `python gate.py` already running.
The start-up line says `Stripe test mode` (real key) or `OFFLINE: fake Stripe` (no key yet; say so out loud).
Type each line exactly. About 90 seconds.

| # | Type | Wait for | Say |
| --- | --- | --- | --- |
| 1 | `@student: research does label smoothing help a small ResNet on CIFAR-10?` | `RESEARCHER:` plan, `@researcher files the request`, `HOLD PLACED` | "The student asks a question. Grok's researcher agent designs the experiment, prices it, and asks for the money itself. Stripe holds it, doesn't charge it." |
| 2 | (refresh Dashboard) | **Uncaptured** | "Reserved, not spent." |
| 3 | `@researcher: approve` | `REFUSED: only @pi can approve` | "The agent tries to approve its own spend. Refused. The rule is in code, not in a prompt." |
| 4 | `@pi: approve` | `CAPTURED`, then `JOB READY (experimenter)` | "The PI signs. Now it's charged, and only now does the experimenter agent write the job, held to what was paid for." |
| 5 | (refresh Dashboard) | **Succeeded** | |
| 6 | `@student: full hyperparameter sweep, about $90` | `REFUSED: over the lab cap` | "The cap lives in code. No agent ever sees it, so none can talk around it." |
| 7 | `@pi: log` | notebook lines | "Every decision, by every agent and person, is logged." |

Optional extra beats:

- `@student: two more seeds of the ResNet baseline on one A100 for about 3 hours` (no `$`: Grok estimates the cost), then `@pi: reject` shows **Canceled** on the Dashboard.
- `@pi: my own quick test, $5`, then `@pi: approve` is refused: the PI can't approve their own request. `@pi: reject` withdraws it.

The researcher's plan and cost differ run to run (it's Grok). If it ever goes over the cap, that's the cap working; follow up with a smaller question.

Backup if Wi-Fi or a key fails: `python gate.py --offline` runs the same story against a local fake Stripe.

## 60-second pitch

AI agents can now ask to spend money. In a research lab, that money is the PI's grant. Countersign puts a human signature between an agent's request and the charge. A student asks a question; Grok's researcher agent turns it into a costed experiment plan and requests the money itself. Stripe places a hold on the lab card: reserved, not spent. The agent tries to approve its own spend: refused. Only the PI can release it, and never for their own request. Once the PI signs, Grok's experimenter agent writes the job, and code cuts it to what was actually paid for. A request over the lab's cap never reaches Stripe, because the cap lives in code no agent can see. Agents propose, people countersign, payments enforce it.
