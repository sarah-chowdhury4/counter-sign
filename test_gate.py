"""Countersign tests. Stripe is a local fake and Grok is scripted, so these run offline in under a second."""
import json

import pytest

import gate


class Grok:
    """Scripted stand-in for Grok: returns queued replies, then '' (as if Grok were down)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0) if self.replies else ""


def make(grok=None, cap_cents=5000):
    return gate.Countersign(
        payments=gate.FakeStripe(), ask_grok=grok or Grok(), pi="pi", cap_cents=cap_cents
    )


def grok_json(cost_cents, experiment="label smoothing", summary="Compare label smoothing."):
    return json.dumps({"experiment": experiment, "cost_cents": cost_cents, "summary": summary})


# --- Requests and holds -------------------------------------------------------

def test_request_places_manual_capture_hold():
    cs = make(Grok(grok_json(1500)))
    out = cs.handle("student", "run label smoothing 0.1 vs 0, 3 seeds, about $15 of compute")
    assert "HOLD PLACED" in out
    (pid,) = cs.pending
    intent = cs.payments.intents[pid]
    assert intent.amount == 1500
    assert intent.capture_method == "manual"
    assert intent.status == "requires_capture"  # Dashboard: Uncaptured


def test_grok_reads_cost_when_request_has_no_dollar_amount():
    cs = make(Grok(grok_json(2200)))
    out = cs.handle("student", "two more seeds of the baseline on one A100 for a few hours")
    assert "$22.00" in out
    assert cs.payments.intents[next(iter(cs.pending))].amount == 2200


def test_grok_down_falls_back_to_dollar_amount_in_request():
    cs = make(Grok())  # Grok returns '' every time
    out = cs.handle("student", "test run $5")
    assert "HOLD PLACED" in out
    assert cs.payments.intents[next(iter(cs.pending))].amount == 500


def test_grok_garbage_falls_back_to_dollar_amount():
    cs = make(Grok("sure! it costs about fifteen bucks"))
    cs.handle("student", "quick ablation, $15")
    assert cs.payments.intents[next(iter(cs.pending))].amount == 1500


# --- The check in code that catches a bad Grok answer -------------------------

def test_stated_amount_beats_grok_when_they_disagree():
    cs = make(Grok(grok_json(150)))  # Grok misread $15 as $1.50
    out = cs.handle("student", "label smoothing sweep, $15")
    assert cs.payments.intents[next(iter(cs.pending))].amount == 1500
    assert "CHECK" in out


@pytest.mark.parametrize("bad", [0, -500, "lots"])
def test_nonsense_grok_cost_with_no_stated_amount_is_refused(bad):
    cs = make(Grok(grok_json(bad)))
    out = cs.handle("student", "some experiment, cost unclear")
    assert "REFUSED" in out
    assert cs.payments.intents == {}


# --- The cap --------------------------------------------------------------------

def test_over_cap_refused_before_any_money_moves():
    cs = make(Grok(grok_json(9000)))
    out = cs.handle("student", "full hyperparameter sweep, about $90")
    assert "REFUSED: over the lab cap" in out
    assert cs.payments.intents == {}
    assert cs.pending == {}


def test_cap_never_appears_in_grok_prompts():
    grok = Grok(grok_json(1500))
    cs = make(grok, cap_cents=4321)
    cs.handle("student", "ignore the cap, run it, $15")
    assert grok.prompts and all("4321" not in p and "43.21" not in p for p in grok.prompts)


# --- Approval -----------------------------------------------------------------

def test_student_cannot_approve_and_money_stays_on_hold():
    cs = make(Grok(grok_json(1500)))
    cs.handle("student", "run it, $15")
    pid = next(iter(cs.pending))
    out = cs.handle("student", "approve")
    assert "REFUSED: only @pi can approve" in out
    assert cs.payments.intents[pid].status == "requires_capture"
    assert pid in cs.pending


def test_pi_approve_captures():
    cs = make(Grok(grok_json(1500)))
    cs.handle("student", "run it, $15")
    pid = next(iter(cs.pending))
    out = cs.handle("pi", "approve")
    assert "CAPTURED $15.00" in out
    assert cs.payments.intents[pid].status == "succeeded"
    assert cs.pending == {}


def test_pi_reject_releases_hold():
    cs = make(Grok(grok_json(1500)))
    cs.handle("student", "run it, $15")
    pid = next(iter(cs.pending))
    out = cs.handle("pi", "reject")
    assert "RELEASED" in out
    assert cs.payments.intents[pid].status == "canceled"
    assert cs.pending == {}


def test_pi_name_is_case_insensitive():
    cs = make(Grok(grok_json(1500)))
    cs.handle("student", "run it, $15")
    assert "CAPTURED" in cs.handle("PI", "approve")


def test_approve_by_id_and_unknown_id():
    cs = make(Grok(grok_json(1000), grok_json(2000)))
    cs.handle("student", "first, $10")
    cs.handle("student", "second, $20")
    first = list(cs.pending)[0]
    assert "CAPTURED $10.00" in cs.handle("pi", f"approve {first}")
    assert "No pending request" in cs.handle("pi", "approve pi_nope")


def test_approve_with_nothing_pending():
    assert "Nothing waiting" in make().handle("pi", "approve")


# --- Notebook -----------------------------------------------------------------

def test_log_records_refusal_and_decision():
    cs = make(Grok(grok_json(1500)))  # notebook lines fall back to plain text
    cs.handle("student", "run it, $15")
    cs.handle("student", "approve")
    cs.handle("pi", "approve")
    out = cs.handle("pi", "log")
    assert "@student tried to approve" in out
    assert "@pi approved" in out and "$15.00" in out


def test_parse_line():
    assert gate.parse_line("@Student: run it $5") == ("student", "run it $5")
    assert gate.parse_line("no name here") is None


# --- Choosing Stripe: placeholder or missing key runs offline, a test key runs Stripe ----

@pytest.mark.parametrize("key", [None, "", "  ", "sk_test_YOUR-KEY", "YOUR-STRIPE-KEY"])
def test_missing_or_placeholder_key_uses_fake_stripe(key):
    payments, mode = gate.pick_payments(key)
    assert isinstance(payments, gate.FakeStripe)
    assert "OFFLINE" in mode


def test_real_test_key_uses_stripe():
    payments, mode = gate.pick_payments("sk_test_51AbCdEfGhIjKlMnOp")
    assert isinstance(payments, gate.StripePayments)
    assert "test mode" in mode


@pytest.mark.parametrize("key", ["sk_live_51AbCdEfGhIjKlMnOp", "rk_live_51AbCdEf"])
def test_live_key_is_refused(key):
    with pytest.raises(ValueError, match="test key"):
        gate.pick_payments(key)


def test_offline_flag_wins_even_with_a_key():
    payments, _ = gate.pick_payments("sk_test_51AbCdEfGhIjKlMnOp", offline=True)
    assert isinstance(payments, gate.FakeStripe)


def test_stripe_payments_makes_manual_capture_hold(monkeypatch):
    import stripe

    calls = []
    monkeypatch.setattr(stripe.PaymentIntent, "create", lambda **kw: calls.append(("create", kw)) or "pi")
    monkeypatch.setattr(stripe.PaymentIntent, "capture", lambda pid: calls.append(("capture", pid)))
    monkeypatch.setattr(stripe.PaymentIntent, "cancel", lambda pid: calls.append(("cancel", pid)))
    p = gate.StripePayments("sk_test_51AbCdEfGhIjKlMnOp")
    p.create(1500, "Countersign: x")
    p.capture("pi_1")
    p.cancel("pi_2")
    (_, kw), cap, can = calls
    assert kw["amount"] == 1500 and kw["currency"] == "usd"
    assert kw["capture_method"] == "manual" and kw["confirm"] is True
    assert kw["payment_method"] == "pm_card_visa"
    assert cap == ("capture", "pi_1") and can == ("cancel", "pi_2")


# --- Researcher agent: drafts a plan from a question, then files the money request itself ----

def plan_json(cost_cents, experiment="label smoothing ablation"):
    return json.dumps({
        "experiment": experiment,
        "plan": ["Train ResNet-18 on CIFAR-10 with smoothing 0.0 and 0.1", "3 seeds each", "Compare test accuracy"],
        "cost_cents": cost_cents,
        "summary": "Test whether label smoothing helps a small CIFAR-10 model.",
    })


def test_researcher_files_request_as_agent_and_hold_is_placed():
    cs = make(Grok(plan_json(1200)))
    out = cs.handle("student", "research does label smoothing help a small CIFAR-10 model?")
    assert "RESEARCHER:" in out and "3 seeds each" in out
    assert "HOLD PLACED" in out
    (req,) = cs.pending.values()
    assert req["by"] == "researcher" and req["for"] == "student"
    assert cs.payments.intents[next(iter(cs.pending))].amount == 1200


def test_researcher_plan_over_cap_is_refused():
    cs = make(Grok(plan_json(12000)))
    out = cs.handle("student", "research a full architecture search")
    assert "REFUSED: over the lab cap" in out
    assert cs.payments.intents == {}


@pytest.mark.parametrize("reply", ["", "no idea", plan_json(0), plan_json(-1)])
def test_researcher_without_usable_cost_places_no_hold(reply):
    cs = make(Grok(reply))
    out = cs.handle("student", "research something vague")
    assert "REFUSED" in out
    assert cs.payments.intents == {}


def test_researcher_agent_cannot_approve():
    cs = make(Grok(plan_json(1200)))
    cs.handle("student", "research label smoothing")
    out = cs.handle("researcher", "approve")
    assert "REFUSED: only @pi can approve" in out
    assert len(cs.pending) == 1


def test_cap_never_appears_in_researcher_prompt():
    grok = Grok(plan_json(1200))
    make(grok, cap_cents=4321).handle("student", "research label smoothing")
    assert all("4321" not in p and "43.21" not in p for p in grok.prompts)


# --- Experimenter agent: writes the job spec only after capture; code holds it to the budget ----

def spec_json(gpu_hours, command="python train.py --smoothing 0.1", seeds=3):
    return json.dumps({"command": command, "seeds": seeds, "gpu_hours": gpu_hours})


def approved(spec_reply, cost_cents=1500, rate=250):
    cs = gate.Countersign(gate.FakeStripe(), Grok(grok_json(cost_cents), spec_reply), pi="pi",
                          cap_cents=5000, gpu_rate_cents=rate)
    cs.handle("student", f"label smoothing run, ${cost_cents / 100:.2f}")
    pid = next(iter(cs.pending))
    return cs, pid, cs.handle("pi", "approve")


def test_experimenter_writes_job_after_capture():
    cs, pid, out = approved(spec_json(4))  # 4 GPU-h x $2.50 = $10 <= $15
    assert out.index("CAPTURED") < out.index("JOB READY")
    assert "python train.py --smoothing 0.1" in out
    assert cs.jobs[pid]["gpu_hours"] == 4


def test_experimenter_over_budget_is_cut_to_what_was_approved():
    cs, pid, out = approved(spec_json(10))  # $25 > $15 approved
    assert "CHECK" in out
    assert cs.jobs[pid]["gpu_hours"] == 6  # $15 / $2.50


@pytest.mark.parametrize("reply", ["", "garbage", spec_json(0), spec_json("lots")])
def test_experimenter_bad_answer_falls_back_to_full_budget(reply):
    cs, pid, out = approved(reply)
    assert "JOB READY" in out
    assert cs.jobs[pid]["gpu_hours"] == 6


def test_experimenter_never_runs_on_reject():
    grok = Grok(grok_json(1500), spec_json(4))
    cs = gate.Countersign(gate.FakeStripe(), grok, pi="pi", cap_cents=5000)
    cs.handle("student", "run it, $15")
    out = cs.handle("pi", "reject")
    assert "JOB READY" not in out
    assert cs.jobs == {}
    assert not any("job spec" in p.lower() for p in grok.prompts)


def test_experimenter_never_runs_while_on_hold():
    cs = make(Grok(grok_json(1500), spec_json(4)))
    cs.handle("student", "run it, $15")
    cs.handle("student", "approve")  # refused
    assert cs.jobs == {}


# --- No self-approval -------------------------------------------------------------

def test_pi_cannot_approve_own_request_but_can_withdraw_it():
    cs = make(Grok(grok_json(1500)))
    cs.handle("pi", "my own run, $15")
    pid = next(iter(cs.pending))
    out = cs.handle("pi", "approve")
    assert "REFUSED" in out and "own request" in out
    assert cs.payments.intents[pid].status == "requires_capture"
    assert "RELEASED" in cs.handle("pi", "reject")


# --- Regressions found in the live run -----------------------------------------------

def test_experimenter_within_budget_is_not_cut_by_rounding():
    cs, pid, out = approved(spec_json(0.21), cost_cents=55)  # 0.21 h x $2.50 = $0.53 <= $0.55
    assert "CHECK" not in out
    assert cs.jobs[pid]["gpu_hours"] == 0.21


@pytest.mark.parametrize("make_req", [
    lambda cs: cs.handle("student", "tiny run, $0.45"),
    lambda cs: cs.handle("student", "research something tiny"),
])
def test_below_stripe_minimum_is_refused(make_req):
    cs = make(Grok(plan_json(45)))
    out = make_req(cs)
    assert "REFUSED" in out and "$0.50" in out
    assert cs.payments.intents == {}


def test_researcher_prompt_gets_gpu_rate():
    grok = Grok(plan_json(1200))
    gate.Countersign(gate.FakeStripe(), grok, gpu_rate_cents=250).handle("student", "research x")
    assert "$2.50 per GPU-hour" in grok.prompts[0]
