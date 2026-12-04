import asyncio
import time
from types import SimpleNamespace

from app.core.inference.llm_client import TokenBucketRateLimiter
from app.orchestration.cro_intelligence import form_analysis
from app.domain.models import FormAuditItem


def test_penalize_halves_once_per_cooldown_and_pauses():
    rl = TokenBucketRateLimiter(rpm=30, tpm=10**9, adaptive=True)
    rl.penalize(0)
    assert rl.rpm == 15
    assert rl.cooldown_until > time.time() + 5
    # a burst of concurrent 429s inside the same cool-down must not collapse the budget
    rl.penalize(0)
    rl.penalize(0)
    assert rl.rpm == 15


def test_reward_recovers_budget_up_to_ceiling():
    rl = TokenBucketRateLimiter(rpm=4, tpm=10**9, adaptive=True)
    rl.rpm = 2
    for _ in range(30):
        rl.reward()
    assert rl.rpm == 4


def test_non_adaptive_limiter_unchanged():
    rl = TokenBucketRateLimiter(rpm=30, tpm=10**9)
    rl.penalize(30)
    assert rl.rpm == 30 and rl.cooldown_until == 0.0


def test_acquire_waits_for_shared_cooldown():
    rl = TokenBucketRateLimiter(rpm=30, tpm=10**9, adaptive=True)
    rl.cooldown_until = time.time() + 0.5

    async def go():
        t0 = time.time()
        await rl.acquire(10)
        return time.time() - t0

    assert asyncio.run(go()) >= 0.45


def test_form_analysis_accepts_pydantic_form_items():
    cro = SimpleNamespace(form_friction=SimpleNamespace(forms=[
        FormAuditItem(page_url="https://x.com/contact", form_id="f1", input_count=5,
                      required_fields_count=3, submit_button_text="Send", privacy_notice_present=True)
    ]))
    ci = {"forms": [{"page_url": "https://x.com/contact", "form_id": "f1", "purpose": "contact"}]}
    out = form_analysis(ci, cro)
    assert out  # used to raise AttributeError: 'FormAuditItem' object has no attribute 'get'
    rows = out.get("forms") if isinstance(out, dict) else out
    assert rows and rows[0]["fields"] == 5 and rows[0]["submit_label"] == "Send"
