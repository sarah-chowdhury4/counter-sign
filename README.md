# Countersign

**A PhD student's agent asks to spend the lab's grant on compute. Grok reads the request, Stripe holds the money, and only the PI can release it.**

[![tests](https://github.com/sarah-chowdhury4/countersign/actions/workflows/tests.yml/badge.svg)](https://github.com/sarah-chowdhury4/countersign/actions/workflows/tests.yml) · Built with Grok (xAI API) and Stripe (test mode) · One Python file

See it with no accounts or keys:

```
git clone https://github.com/sarah-chowdhury4/countersign && cd countersign
pip install -r requirements.txt
python gate.py --offline
```

## The problem

AI agents can now ask to spend money. In a research lab, students (and the agents working for them) request cloud compute every day, but the money is the PI's grant.

- A student's agent can burn the budget in one bad sweep.
- Approval lives in chat threads, so nobody can say later who said yes.
- A rule written in a prompt ("don't spend more than $50") can be talked around.

## What it does

| Part | Job | Human decision |
| --- | --- | --- |
| Grok | Reads a plain-language request and returns experiment name, cost and summary as JSON. Writes lab-notebook lines. | None. Grok only proposes. |
| Code (`gate.py`) | Checks Grok's cost, enforces the lab cap, decides who may approve. | None. Rules are fixed in code. |
| Stripe | Places a hold (authorized, not charged), then captures or cancels it. | **The PI** approves (capture) or rejects (release). |

### See it work

A real run: live Grok, local fake Stripe (`--offline`).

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

1. **Student asks**, typed as `@student: <request>`.
2. **Grok reads it** and returns `{"experiment", "cost_cents", "summary"}` as JSON.
3. **Code checks Grok.** If the request states a `$` amount and Grok disagrees, the stated amount wins (`CHECK:` line). A zero, negative or unreadable cost with no stated amount is refused. If Grok is down, the `$` amount is used.
4. **Code enforces the cap.** Over `CAP_CENTS` is refused before Stripe is called. The cap is never sent to Grok.
5. **Stripe places a hold:** a PaymentIntent with `capture_method=manual`. Dashboard: **Uncaptured**.
6. **Only the PI decides.** Anyone else typing `approve` or `reject` is refused and logged. PI `approve` captures (**Succeeded**). PI `reject` cancels (**Canceled**, nothing charged).
7. **Grok writes the notebook line.** Code checks every `@name` and `$` amount survived the rewrite, or keeps the original line.

## Why Grok and Stripe are central

| Service | Used for | Where | Without it |
| --- | --- | --- | --- |
| Grok (xAI API, `grok-4.7`) | Turning plain-language requests into a structured cost | `Countersign.read_request` in `gate.py` | Students must type exact costs; no natural requests |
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

The start-up line shows the mode: `Stripe test mode` once a real test key is set, `OFFLINE: fake Stripe` otherwise. No code changes are needed to switch. Watch the holds on the Stripe Dashboard's test-mode Payments page. The demo script is in [demo/script.md](demo/script.md).

## Engineering

- **28 tests** (`python -m pytest -q`, under a second) cover the hold, PI-only approval, capture, release, the cap, Grok-down fallback, Grok garbage, Grok disagreeing with the stated amount, that the cap never reaches a Grok prompt, the exact Stripe calls (manual-capture hold, capture, cancel), and key handling (missing or placeholder key runs offline, live key refused).
- Written test-first: the tests were committed before they passed.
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
- Pending requests and the notebook live in memory and reset on restart.
- Tested: the offline demo with live Grok, and the tests, on Windows 11. The Stripe test-mode path has not run against Stripe's servers yet: it follows Stripe's manual-capture docs, and tests check the exact calls it makes. CI covers Ubuntu, Windows and macOS.

## Project layout

```
gate.py            the whole app: Grok client, Stripe and fake Stripe, the gate, the REPL
test_gate.py       28 tests, offline
demo/script.md     live demo script and 60-second pitch
.env.example       config template
```

## Built during the hackathon

Built in one hour on 27 Nov 2026. See the commit history.
