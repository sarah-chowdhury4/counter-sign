# Countersign

**A PhD student's research agent asks to spend the lab's grant on compute. Grok plans the experiment, Stripe holds the money, and only the PI can release it.**

[![tests](https://github.com/sarah-chowdhury4/counter-sign/actions/workflows/tests.yml/badge.svg)](https://github.com/sarah-chowdhury4/counter-sign/actions/workflows/tests.yml) · Built with Grok (xAI API) and Stripe (test mode) · One Python file

See it with no accounts or keys.

**Browser walkthrough** (a scripted visual of the story; no Python, no Grok, no Stripe). From this folder:

- Windows: `start demo\index.html`
- macOS: `open demo/index.html`
- Linux: `xdg-open demo/index.html`

Or double-click [demo/index.html](demo/index.html).

**Real gate, offline:**

```
git clone https://github.com/sarah-chowdhury4/counter-sign && cd counter-sign
pip install -r requirements.txt
python gate.py --offline
```

## The problem

AI agents can now ask to spend money. In a research lab, students (and the agents working for them) request cloud compute every day, but the money is the PI's grant.

- A student's agent can burn the budget in one bad sweep.
- Approval lives in chat threads, so nobody can say later who said yes.
- A rule written in a prompt ("don't spend more than $50") can be talked around.

## What it does

| Who | Kind | Job | Can't |
| --- | --- | --- | --- |
| `@researcher` | Grok agent | Turns a student's question into a 3-step experiment plan with a cost, then files the money request **under its own name** | Approve anything, see the cap |
| `@experimenter` | Grok agent | Writes the job spec (command, seeds, GPU-hours) **only after the PI's capture** | Run on a hold or a rejected request, exceed what was paid for |
| Request reader | Grok | Reads plain requests (`@student: ...`) into experiment, cost and summary | Override a stated `$` amount |
| Notebook | Grok | Rewrites each decision as a lab-notebook line | Drop a name or an amount |
| `@student` and others | Human | Ask for experiments, directly or with `research` | Approve or reject |
| **`@pi`** | **Human** | **Approves (Stripe capture) or rejects (Stripe cancel)** | Approve their own request |
| `gate.py` | Code | Every rule above, plus the lab cap and Stripe's $0.50 minimum | (It's the referee) |
| Stripe | Payments | Holds, captures or releases the money | |

### See it work

The same story is the browser walkthrough in [demo/index.html](demo/index.html). The transcript below is a real run: live Grok, local fake Stripe (`--offline`). With the agents:

```
> @student: research does label smoothing help a small ResNet on CIFAR-10?
  RESEARCHER: A 0.8 GPU-hour paired run checks whether label smoothing 0.1 beats no smoothing for a small ResNet-20 on CIFAR-10. | cost $2.00
    1. Train CIFAR ResNet-20 from scratch for 50 epochs (SGD, batch 128) with label smoothing 0.0 vs 0.1, two seeds each
    2. Log final test accuracy for all four runs on the CIFAR-10 test set
    3. Compare mean test accuracy (smoothing minus baseline) against the seed-to-seed spread
  @researcher files the request for @student.
  HOLD PLACED: pi_fake_0001 $2.00 status=requires_capture (Dashboard: Uncaptured). Waiting for @pi.
> @researcher: approve
  REFUSED: only @pi can approve. @researcher is not the PI. Money stays on hold.
> @pi: approve
  CAPTURED $2.00. Status: succeeded. Experiment can run.
  JOB READY (experimenter): python train_resnet20_cifar10.py --epochs 50 --batch-size 128 --optimizer sgd --label-smoothing 0.0 0.1 --seeds 2 --log-test-acc | seeds 2 | 0.8 GPU-hours ($2.00 of $2.00 approved)
  NOTEBOOK: @pi approved 'ls-resnet20-cifar10' ($2.00), requested by @researcher for @student.
```

When an agent asks for more than was paid for, code cuts it (from a test):

```
  CHECK: experimenter asked for 10 GPU-hours ($25.00), but $15.00 was approved. Cut to 6 GPU-hours.
```

Plain requests, reject and the cap:

```
> @student: run label smoothing 0.1 vs 0, 3 seeds, about $15 of compute
  GROK: Compare label smoothing 0.1 versus 0 with three seeds. | cost $15.00
  HOLD PLACED: pi_fake_0001 $15.00 status=requires_capture (Dashboard: Uncaptured). Waiting for @pi.
> @student: approve
  REFUSED: only @pi can approve. @student is not the PI. Money stays on hold.
> @pi: approve
  CAPTURED $15.00. Status: succeeded. Experiment can run.
> @student: two more seeds of the ResNet baseline on one A100 for about 3 hours
  GROK: Run two more seeds of the ResNet baseline on one A100 for about 3 hours. | cost $7.50
  HOLD PLACED: pi_fake_0002 $7.50 status=requires_capture (Dashboard: Uncaptured). Waiting for @pi.
> @pi: reject
  RELEASED $7.50. Status: canceled. No money charged.
> @student: full hyperparameter sweep, about $90
  GROK: Run a full hyperparameter sweep. | cost $90.00
  REFUSED: over the lab cap. Nothing held.
> @pi: log
  - @student tried to approve pi_fake_0001; refused, not the PI.
  - @pi approved 'label smoothing 0.1 vs 0 x3 seeds' ($15.00); requested by @student.
  - @pi rejected @student's request for 'ResNet baseline x2 seeds' ($7.50).
  - Refused @student request for full hyperparameter sweep ($90.00): over lab cap.
```

## How it works

```mermaid
flowchart LR
  S[student] -- "research question" --> R[researcher agent<br/>Grok]
  S -- "plain request" --> G[request reader<br/>Grok]
  R -- "plan + cost, as @researcher" --> C{gate.py<br/>checks, cap}
  G -- "cost" --> C
  C -- "refused" --> N[notebook]
  C -- "hold" --> H[Stripe<br/>Uncaptured]
  P[PI] -- "approve" --> X[Stripe capture<br/>Succeeded]
  P -- "reject" --> Y[Stripe cancel<br/>Canceled]
  H --> P
  X --> E[experimenter agent<br/>Grok]
  E -- "job spec" --> B{gate.py<br/>budget check}
  B --> J[JOB READY]
```

1. **Student asks**: a plain request (`@student: <request>`) or a question (`@student: research <question>`).
2. **Grok reads or plans it.** For `research`, the researcher agent drafts a plan and cost (it's told the lab's GPU rate, never the cap) and files the request as `@researcher`.
3. **Code checks Grok.** A stated `$` amount beats Grok's figure (`CHECK:` line). A zero, negative or unreadable cost is refused. Under Stripe's $0.50 minimum is refused.
4. **Code enforces the cap.** Over `CAP_CENTS` is refused before Stripe is called.
5. **Stripe places a hold:** a PaymentIntent with `capture_method=manual`. Dashboard: **Uncaptured**.
6. **Only the PI decides**, and never on their own request. Anyone else, agents included, is refused and logged. `approve` captures (**Succeeded**); `reject` cancels (**Canceled**).
7. **The experimenter agent writes the job spec**, only after capture. Code checks GPU-hours × `GPU_RATE_CENTS` against the amount captured and cuts the spec to fit.
8. **Grok writes the notebook line.** Code checks every `@name` and `$` amount survived, or keeps the original line.

## Why Grok and Stripe are central

| Service | Used for | Where | Without it |
| --- | --- | --- | --- |
| Grok (xAI API, `grok-4.7`) | Researcher agent: question to costed experiment plan | `Countersign.research` in `gate.py` | Students must design and cost experiments themselves |
| Grok | Experimenter agent: approved plan to job spec | `Countersign.write_job` | No runnable spec after approval |
| Grok | Turning plain-language requests into a structured cost | `Countersign.read_request` | Students must type exact costs; no natural requests |
| Grok | Lab-notebook lines | `Countersign.log` | Plain log lines only |
| Stripe PaymentIntents, manual capture | Holding money without charging | `StripePayments.create` | Nothing is reserved: approval would be a promise, not money |
| Stripe capture / cancel | Charging on PI approval, releasing on rejection | `StripePayments.capture`, `.cancel` | No enforcement: the gate couldn't move or release money |

## Run it for real

Prerequisites: Python 3.10+, a Stripe account in **test mode**, an xAI API key.

Windows (PowerShell):

```powershell
python -m venv ..\.venv
..\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # then edit .env
python gate.py
```

macOS / Linux:

```bash
python3 -m venv ../.venv
source ../.venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then edit .env
python gate.py
```

`.env` keys:

| Key | Value |
| --- | --- |
| `STRIPE_SECRET_KEY` | `sk_test_...` from the Stripe Dashboard (test mode). While it's missing or still the placeholder, the app runs on a local fake Stripe and says so in its start-up line. Live keys are refused. |
| `XAI_API_KEY` | From console.x.ai. Optional: without it, put `$` amounts in requests. |
| `XAI_MODEL` | Optional. Blank uses `grok-4.7`. |
| `PI_USER` | Username allowed to approve (default `pi`). |
| `CAP_CENTS` | Lab hard cap in cents (default `5000` = $50). |
| `GPU_RATE_CENTS` | Lab's GPU price per hour in cents (default `250` = $2.50). Used for agent plans and the job budget check. |

The start-up line shows the mode: `Stripe test mode` once a real test key is set, `OFFLINE: fake Stripe` otherwise. No code changes are needed to switch. Watch the holds on the Stripe Dashboard's test-mode Payments page. The demo script is in [demo/script.md](demo/script.md).

## Engineering

- **49 tests** (`python -m pytest -q`, under a second) cover the hold, PI-only approval, no self-approval, capture, release, the cap, Stripe's minimum, Grok-down fallback, Grok garbage, Grok disagreeing with the stated amount, that the cap never reaches any Grok prompt, both agents (researcher can't approve; experimenter only runs after capture and is cut to budget), the exact Stripe calls, and key handling.
- Written test-first. Three regression tests come from bugs the live run found: a $0.45 plan under Stripe's minimum, the researcher not knowing the GPU rate, and a rounding error that cut an in-budget job.
- CI runs the tests and the offline demo on Ubuntu, Windows and macOS.
- Money is integer cents. Only Stripe test keys are accepted. `.env` is git-ignored.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Start-up says `OFFLINE: fake Stripe` | No real test key found. Put a `sk_test_` key in `.env` next to `gate.py`. |
| `Refusing to start: Live Stripe keys are refused` | Use the test-mode key, not the live one. |
| `(Grok unavailable: ...)` | Check `XAI_API_KEY` and credit. The demo still works when requests include `$` amounts. |
| Grok model not found | Set `XAI_MODEL` to a model your xAI console lists. |
| Payment not on the Dashboard | Switch the Dashboard to test mode. |
| Every HTTPS call fails, key is right | Antivirus HTTPS scanning may be intercepting Python. Add an exception for `python.exe`. |

## Honest limits

- Terminal only. Usernames are typed, not signed in, so the PI check shows the rule, not real authentication.
- One Stripe test card (`pm_card_visa`). Card holds expire after about 7 days.
- Pending requests, job specs and the notebook live in memory and reset on restart.
- The experimenter writes the job spec; it does not launch compute. The command it writes is Grok's and has not been run.
- [demo/index.html](demo/index.html) replays recorded runs in the browser. It does not call Grok or Stripe.
- Tested: the offline demo with live Grok, and the tests, on Windows 11. The Stripe test-mode path has not run against Stripe's servers yet: it follows Stripe's manual-capture docs, and tests check the exact calls it makes. CI covers Ubuntu, Windows and macOS.

## Project layout

```
gate.py            the whole app: Grok client and agents, Stripe and fake Stripe, the gate, the REPL
test_gate.py       49 tests, offline
demo/index.html    browser walkthrough of the story, no setup
demo/script.md     live demo script and 60-second pitch
.env.example       config template
```

## Built during the hackathon

Built in one hour on 27 Nov 2026. See the commit history.
