"""Countersign: Grok reads experiment requests, Stripe holds the money, only the PI releases it.

Run:  python gate.py            (Stripe test mode once a sk_test_ key is in .env; until then, a local fake)
      python gate.py --offline  (local fake Stripe, no keys needed; Grok used only if XAI_API_KEY is set)
"""
import argparse
import itertools
import json
import os
import re
import sys
from types import SimpleNamespace

STRIPE_MIN_CENTS = 50  # Stripe's minimum charge in USD
TEST_KEY = re.compile(r"^[sr]k_test_[A-Za-z0-9]{10,}$")
LIVE_KEY = re.compile(r"^[sr]k_live_")
DOLLARS = re.compile(r"\$\s?(\d+(?:\.\d{1,2})?)")
LINE = re.compile(r"@(\w+):\s*(.+)")


def money(cents):
    return f"${cents / 100:.2f}"


def parse_line(line):
    """'@Name: message' -> ('name', 'message'), or None."""
    m = LINE.match(line.strip())
    return (m.group(1).lower(), m.group(2).strip()) if m else None


def stated_cents(text):
    m = DOLLARS.search(text)
    return round(float(m.group(1)) * 100) if m else None


# --- Payments -------------------------------------------------------------------

class StripePayments:
    """Real Stripe (test mode). A manual-capture PaymentIntent is a hold: authorized, not charged."""

    def __init__(self, api_key):
        import stripe

        if not TEST_KEY.match(api_key):
            raise ValueError("STRIPE_SECRET_KEY must be a Stripe test key (sk_test_...).")
        stripe.api_key = api_key
        self.stripe = stripe

    def create(self, amount, description):
        return self.stripe.PaymentIntent.create(
            amount=amount,
            currency="usd",
            payment_method="pm_card_visa",  # Stripe's test card
            payment_method_types=["card"],
            capture_method="manual",        # authorize now, charge only on capture
            confirm=True,
            description=description,
        )

    def capture(self, pid):
        return self.stripe.PaymentIntent.capture(pid)

    def cancel(self, pid):
        return self.stripe.PaymentIntent.cancel(pid)


class FakeStripe:
    """Local stand-in with the same states Stripe shows: requires_capture -> succeeded | canceled."""

    def __init__(self):
        self.intents = {}
        self._ids = itertools.count(1)

    def create(self, amount, description):
        pid = f"pi_fake_{next(self._ids):04d}"
        self.intents[pid] = SimpleNamespace(
            id=pid, amount=amount, amount_received=0, description=description,
            capture_method="manual", status="requires_capture",
        )
        return self.intents[pid]

    def _get(self, pid):
        intent = self.intents[pid]
        if intent.status != "requires_capture":
            raise ValueError(f"{pid} is {intent.status}, not on hold")
        return intent

    def capture(self, pid):
        intent = self._get(pid)
        intent.status, intent.amount_received = "succeeded", intent.amount
        return intent

    def cancel(self, pid):
        intent = self._get(pid)
        intent.status = "canceled"
        return intent


def pick_payments(key, offline=False):
    """A real test key -> Stripe test mode. Missing or placeholder key -> local fake. Live key -> refused."""
    key = (key or "").strip()
    if LIVE_KEY.match(key):
        raise ValueError("Live Stripe keys are refused. Use a test key (sk_test_...).")
    if offline or not TEST_KEY.match(key):
        why = "--offline" if offline else "no Stripe test key in .env"
        return FakeStripe(), f"OFFLINE: fake Stripe, {why}"
    return StripePayments(key), "Stripe test mode"


# --- Grok -----------------------------------------------------------------------

def grok_client(api_key, model):
    """Returns ask(prompt) -> str. Never raises: '' means Grok was unavailable."""
    from openai import OpenAI

    client = OpenAI(api_key=api_key, base_url="https://api.x.ai/v1", timeout=30)

    def ask(prompt):
        try:
            r = client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}])
            return (r.choices[0].message.content or "").strip()
        except Exception as e:  # keep the demo alive if Grok is slow or down
            print(f"  (Grok unavailable: {type(e).__name__}: {e})")
            return ""

    return ask


PARSE_PROMPT = (
    "You read research-lab experiment requests and estimate their compute cost. "
    'Reply with JSON only, no prose: {"experiment": "<short name>", "cost_cents": <integer US cents>, '
    '"summary": "<one sentence>"}. If the request states a dollar amount, use it exactly.\n'
    'Example: "two seeds of the baseline, $8" -> '
    '{"experiment": "baseline x2 seeds", "cost_cents": 800, "summary": "Re-run the baseline with two seeds."}\n'
    "Request: "
)

RESEARCHER_PROMPT = (
    "You are a research assistant in an ML lab. Turn the question into one small, concrete experiment "
    "and estimate its cloud compute cost. Reply with JSON only, no prose: "
    '{"experiment": "<short name>", "plan": ["<step>", "<step>", "<step>"], '
    '"cost_cents": <integer US cents>, "summary": "<one sentence>"}. Keep it cheap and specific.\n'
)

EXPERIMENTER_PROMPT = (
    "You are an ML experimenter. Write the job spec for this approved experiment. "
    'Reply with JSON only, no prose: {"command": "<one shell command>", "seeds": <integer>, '
    '"gpu_hours": <number>}. Stay within the approved budget.\n'
)


def ask_json(ask, prompt):
    """Ask Grok for a JSON object. Returns {} on anything that isn't one."""
    raw = ask(prompt)
    try:
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def positive(value, kind=int):
    """kind(value) if it is > 0, else None."""
    try:
        v = kind(value)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


# --- The gate -------------------------------------------------------------------

class Countersign:
    RESEARCHER = "researcher"  # agents act under their own names, so the gate treats them like any requester

    def __init__(self, payments, ask_grok, pi="pi", cap_cents=5000, gpu_rate_cents=250):
        self.payments = payments
        self.ask_grok = ask_grok
        self.pi = pi.lower()
        self.cap_cents = cap_cents  # lives here, never in a Grok prompt
        self.gpu_rate_cents = gpu_rate_cents
        self.pending = {}           # payment intent id -> request
        self.jobs = {}              # payment intent id -> job spec (only after capture)
        self.notebook = []

    # Grok proposes; this code decides.
    def read_request(self, text):
        """Returns (request dict or None, list of output lines)."""
        out = []
        raw = self.ask_grok(PARSE_PROMPT + text)
        try:
            data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
            grok_cents = int(data["cost_cents"])
            if grok_cents <= 0:
                raise ValueError
        except Exception:
            data, grok_cents = {}, None

        stated = stated_cents(text)
        if stated is not None and grok_cents != stated:
            if grok_cents is not None:
                out.append(f"  CHECK: Grok said {money(grok_cents)} but the request says {money(stated)}. Using {money(stated)}.")
            cents = stated
        elif grok_cents is not None:
            cents = grok_cents
        else:
            out.append("  REFUSED: couldn't read a cost. Add a $ amount. Nothing held.")
            return None, out

        req = {
            "experiment": str(data.get("experiment") or text[:40]),
            "summary": str(data.get("summary") or text),
            "cost_cents": cents,
        }
        return req, out

    def log(self, line):
        """Grok rewrites the line; code checks every name and amount survived, else keeps the original."""
        note = self.ask_grok(f"Rewrite as one short lab-notebook line. Keep every @name and $ amount exactly: {line}")
        facts = re.findall(r"@\w+|\$\d+\.\d\d", line)
        if not note or "\n" in note or any(f not in note for f in facts):
            note = line
        self.notebook.append(note)
        return f"  NOTEBOOK: {note}"

    def handle(self, user, msg):
        user = user.lower()
        words = msg.split()
        cmd = words[0].lower() if words else ""

        if cmd in ("approve", "reject"):
            return self.decide(user, cmd, words[1] if len(words) > 1 else None)
        if cmd == "log":
            return "\n".join(f"  - {n}" for n in self.notebook) or "  (notebook empty)"
        if cmd == "research":
            return self.research(user, msg[len(words[0]):].strip())
        req, out = self.read_request(msg)
        if req is None:
            out.append(self.log(f"Request by @{user} refused: no readable cost."))
            return "\n".join(out)
        req["by"] = user
        out.insert(0, f"  GROK: {req['summary']} | cost {money(req['cost_cents'])}")
        return self.hold(req, out)

    def research(self, user, question):
        """Researcher agent drafts a plan; it then files the money request under its own name."""
        rate = self.gpu_rate_cents
        data = ask_json(self.ask_grok, RESEARCHER_PROMPT + (
            f"The lab's cloud GPUs cost {money(rate)} per GPU-hour, so cost_cents = GPU-hours x {rate}.\n"
            f"Question: {question}"))
        cents = positive(data.get("cost_cents"))
        if cents is None:
            return "\n".join([
                "  REFUSED: the researcher agent gave no usable plan or cost. Nothing held.",
                self.log(f"Research for @{user} refused: no usable plan."),
            ])
        steps = [str(s) for s in data.get("plan") or []][:5]
        req = {
            "experiment": str(data.get("experiment") or question[:40]),
            "summary": str(data.get("summary") or question),
            "cost_cents": cents, "by": self.RESEARCHER, "for": user, "plan": steps,
        }
        out = [f"  RESEARCHER: {req['summary']} | cost {money(cents)}"]
        out += [f"    {i}. {s}" for i, s in enumerate(steps, 1)]
        out.append(f"  @{self.RESEARCHER} files the request for @{user}.")
        return self.hold(req, out)

    def hold(self, req, out):
        user = req["by"]
        if req["cost_cents"] < STRIPE_MIN_CENTS:
            out.append(f"  REFUSED: under Stripe's {money(STRIPE_MIN_CENTS)} minimum charge. Nothing held.")
            return "\n".join(out)
        if req["cost_cents"] > self.cap_cents:
            out.append("  REFUSED: over the lab cap. Nothing held.")
            out.append(self.log(f"Request '{req['experiment']}' by @{user} ({money(req['cost_cents'])}) refused: over the lab cap."))
            return "\n".join(out)
        intent = self.payments.create(req["cost_cents"], f"Countersign: {req['experiment']}")
        self.pending[intent.id] = req
        out.append(f"  HOLD PLACED: {intent.id} {money(req['cost_cents'])} status={intent.status} "
                   f"(Dashboard: Uncaptured). Waiting for @{self.pi}.")
        return "\n".join(out)

    def decide(self, user, cmd, pid):
        if not self.pending:
            return "  Nothing waiting for approval."
        pid = pid or list(self.pending)[-1]
        if pid not in self.pending:
            return f"  No pending request {pid}."
        if user != self.pi:
            return "\n".join([
                f"  REFUSED: only @{self.pi} can {cmd}. @{user} is not the PI. Money stays on hold.",
                self.log(f"@{user} tried to {cmd} {pid}; refused, not the PI."),
            ])
        if cmd == "approve" and self.pending[pid]["by"] == self.pi:
            return "\n".join([
                f"  REFUSED: @{self.pi} can't approve their own request. Money stays on hold (reject to withdraw it).",
                self.log(f"@{self.pi} tried to approve their own request {pid}; refused."),
            ])
        req = self.pending.pop(pid)
        lines = []
        if cmd == "approve":
            intent = self.payments.capture(pid)
            lines.append(f"  CAPTURED {money(intent.amount_received)}. Status: {intent.status}. Experiment can run.")
            lines += self.write_job(pid, req)
        else:
            intent = self.payments.cancel(pid)
            lines.append(f"  RELEASED {money(req['cost_cents'])}. Status: {intent.status}. No money charged.")
        done = "approved" if cmd == "approve" else "rejected"
        who = f"@{req['by']}" + (f" for @{req['for']}" if req.get("for") else "")
        lines.append(self.log(f"@{self.pi} {done} '{req['experiment']}' ({money(req['cost_cents'])}), requested by {who}."))
        return "\n".join(lines)

    def write_job(self, pid, req):
        """Experimenter agent writes the job spec, only after capture. Code holds it to what was paid for."""
        budget = req["cost_cents"]
        max_hours = int(budget * 100 / self.gpu_rate_cents) / 100  # most GPU-hours the budget buys
        data = ask_json(self.ask_grok, EXPERIMENTER_PROMPT + (
            f"Experiment: {req['experiment']}. Summary: {req['summary']}. "
            f"Plan: {'; '.join(req.get('plan') or []) or 'none given'}. "
            f"Approved budget: {money(budget)} at {money(self.gpu_rate_cents)} per GPU-hour."))
        out = []
        hours = positive(data.get("gpu_hours"), float)
        if hours is None:
            hours = max_hours
        elif round(hours * self.gpu_rate_cents) > budget:  # compare money, not rounded hours
            out.append(f"  CHECK: experimenter asked for {hours:g} GPU-hours "
                       f"({money(round(hours * self.gpu_rate_cents))}), but {money(budget)} was approved. "
                       f"Cut to {max_hours:g} GPU-hours.")
            hours = max_hours
        job = {
            "command": str(data.get("command") or f"# write the command for: {req['experiment']}"),
            "seeds": positive(data.get("seeds")) or 1,
            "gpu_hours": hours,
        }
        self.jobs[pid] = job
        out.append(f"  JOB READY (experimenter): {job['command']} | seeds {job['seeds']} | "
                   f"{hours:g} GPU-hours ({money(round(hours * self.gpu_rate_cents))} of {money(budget)} approved)")
        return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="use a local fake Stripe instead of Stripe test mode")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Grok uses curly quotes; Windows pipes default to cp1252

    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    pi = os.getenv("PI_USER", "pi").lower()
    cap = int(os.getenv("CAP_CENTS", "5000"))
    xai_key = os.getenv("XAI_API_KEY", "")
    ask = grok_client(xai_key, os.getenv("XAI_MODEL") or "grok-4.7") if xai_key else (lambda prompt: "")

    try:
        payments, mode = pick_payments(os.getenv("STRIPE_SECRET_KEY"), offline=args.offline)
    except ValueError as e:
        sys.exit(f"Refusing to start: {e}")

    import stripe

    cs = Countersign(payments, ask, pi=pi, cap_cents=cap, gpu_rate_cents=int(os.getenv("GPU_RATE_CENTS", "250")))
    print(f"Countersign [{mode}, Grok {'on' if xai_key else 'off'}]. PI is @{pi}. "
          "Type '@name: message': a request, 'research <question>', approve, reject or log. Ctrl+C to quit.")
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        parsed = parse_line(line)
        if not parsed:
            if line.strip():
                print("  Format: @name: message")
            continue
        try:
            print(cs.handle(*parsed))
        except stripe.StripeError as e:
            print(f"  STRIPE ERROR: {e.user_message or e}")


if __name__ == "__main__":
    main()
