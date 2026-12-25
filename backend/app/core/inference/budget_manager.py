"""
Dristik AI Inference Budget Manager & Unit Economics Accounting
Manages per-stage, per-sub-step cost ledgers, page-scaled call limits,
and generates granular zero-fake-data cost breakdowns.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, Any, Optional, Tuple

from app.domain.models import TelemetryData
from app.core.inference.pricing import _LIST_USD_PER_MILLION, canonical_provider

logger = logging.getLogger(__name__)


# AI tokens for one page (input + output, retries included). Long pages get this once per page credit.
# Analysis reads the whole page: up to 8,000 words fit every tier in one try, and higher tiers have room to retry.
PAGE_ANALYSIS_TOKENS = {"starter": 40_000, "growth": 50_000, "premium": 60_000, "enterprise": 80_000}
# Copywriting takes about 10,000 tokens in English, and about 23,000 for the longest prompt in a script like Hindi.
PAGE_COPY_TOKENS = {"starter": 25_000, "growth": 30_000, "premium": 35_000, "enterprise": 50_000}


@dataclass
class AuditBudgetPlan:
    """Per-audit AI call, copy and token limits scaled from pages_crawled."""
    pages_count: int
    depth_mode: str
    max_model_calls: int  # planned calls for this size and tier
    call_limit: int  # where the audit stops: planned calls with headroom, 0 = no AI in this tier
    frontier_copy_page_cap: int
    page_analysis_token_cap: int
    page_copy_token_cap: int
    template_copy_slots: int = 0
    frontier_full_rewrite_cap: int = 0  # 0 = every frontier copy page is a full rewrite


class BudgetManager:
    """
    Central manager for inference cost accounting, stage/sub-step ledger aggregation,
    and the page-scaled limits of autonomous audit runs.
    """

    @staticmethod
    def compute_audit_budget(
        pages_count: int,
        depth_mode: Optional[str] = None,
        tier_id: Optional[str] = None,
    ) -> AuditBudgetPlan:
        """
        AI call, copy and token limits for one audit, from its page count and tier:
          - basic      -> no AI calls (deterministic only)
          - starter    -> max(25, 15 + 2n) planned calls
          - growth     -> max(70, 45 + 3n)
          - premium    -> max(ANALYSIS_MAX_MODEL_CALLS, 140 + 5n)
          - enterprise -> max(650, 360 + 7n)
        ``call_limit`` is the enforced number; cost is measured in the ledger and never stops an audit.
        """
        from app.core.config import settings
        n = max(1, int(pages_count or 1))
        norm_tier = (tier_id or "").strip().lower()

        if norm_tier == "basic":
            return AuditBudgetPlan(
                pages_count=n,
                depth_mode="deterministic_only",
                max_model_calls=0,
                call_limit=0,
                frontier_copy_page_cap=0,
                page_analysis_token_cap=0,
                page_copy_token_cap=0,
            )

        template_slots = 0
        full_rewrite_cap = 0
        mode = (depth_mode or getattr(settings, "AI_DEPTH_MODE", "tiered_frontier") or "tiered_frontier").strip().lower()
        if norm_tier == "enterprise" and not depth_mode:
            # Enterprise page packs: Sonnet for strategy + the copy quota, Luna for page fan-out.
            mode = (getattr(settings, "ENTERPRISE_AI_DEPTH_MODE", "tiered_frontier") or "tiered_frontier").strip().lower()
        elif norm_tier == "starter" and not depth_mode:
            mode = "fast_tier"

        if norm_tier == "starter":
            max_calls = max(25, min(300, 15 + n * 2))
            frontier_copy_cap = 0
        elif norm_tier == "growth":
            max_calls = max(70, min(400, 45 + (n * 3)))
            frontier_copy_cap = min(n, 5)
        elif norm_tier == "enterprise":
            from app.domain.commercial.enterprise_packs import resolve_pack_pricing

            pricing = resolve_pack_pricing(n)
            pack = pricing["pack"]
            # Site-level work (~520 calls) + per-page analysis + Sonnet copy quota, with retry headroom.
            max_calls = max(650, min(4000, 360 + (n * 7)))
            frontier_copy_cap = n if mode == "frontier_all" else min(n, pack.sonnet_copy_pages)
            template_slots = pack.template_copy_slots
            if mode != "frontier_all":
                full_rewrite_cap = min(n, pack.sonnet_full_rewrites)
        elif mode == "frontier_all":
            # 4-pillar enterprise runs need ~520 calls at 10p and ~1,330 at 500p, plus retry headroom.
            max_calls = max(650, min(1800, 360 + (n * 11)))
            frontier_copy_cap = n
        else:
            # Default / premium tiered_frontier (₹20–₹30/page target, with headroom for every registered specialist + AEO + reporting)
            base_floor = int(getattr(settings, "ANALYSIS_MAX_MODEL_CALLS", 150) or 150)
            max_calls = max(base_floor, min(900, 140 + (n * 5)))
            frontier_copy_cap = min(n, 40)

        return AuditBudgetPlan(
            pages_count=n,
            depth_mode=mode,
            max_model_calls=max_calls,
            # One-page audits already make about 70 calls, so every plan has a floor.
            call_limit=max(int(settings.AUDIT_MIN_CALL_LIMIT), int(max_calls * settings.AUDIT_CALL_LIMIT_HEADROOM)),
            frontier_copy_page_cap=frontier_copy_cap,
            page_analysis_token_cap=PAGE_ANALYSIS_TOKENS.get(norm_tier, PAGE_ANALYSIS_TOKENS["premium"]),
            page_copy_token_cap=PAGE_COPY_TOKENS.get(norm_tier, PAGE_COPY_TOKENS["premium"]),
            template_copy_slots=template_slots,
            frontier_full_rewrite_cap=full_rewrite_cap,
        )

    @staticmethod
    def get_rate_card(provider: Optional[str], model: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
        """Returns (input_per_million, output_per_million) if known in official price table."""
        canon = canonical_provider(provider)
        m = (model or "").strip()
        rates = _LIST_USD_PER_MILLION.get((canon, m))
        if rates:
            return rates
        return None, None

    @staticmethod
    def format_rate_formula(provider: Optional[str], model: Optional[str]) -> str:
        """Returns human-readable pricing rate string, e.g. '$3.00/1M in · $15.00/1M out'."""
        in_rate, out_rate = BudgetManager.get_rate_card(provider, model)
        if in_rate is not None and out_rate is not None:
            return f"${in_rate:.2f}/1M in · ${out_rate:.2f}/1M out"
        return "List price / Dynamic"

    @staticmethod
    def generate_full_ledger_breakdown(telemetry: TelemetryData) -> Dict[str, Any]:
        """
        Builds a comprehensive hierarchical step and sub-step breakdown with exact
        math, token counts, and provider vs list price basis.
        """
        stages_ledger = []
        total_calls = telemetry.model_calls_count or 0
        total_in = telemetry.input_tokens or 0
        total_out = telemetry.output_tokens or 0
        total_cost = round(telemetry.estimated_cost_usd or 0.0, 6)
        actual_cost = round(telemetry.actual_cost_usd or 0.0, 6)
        calc_cost = round(telemetry.calculated_cost_usd or 0.0, 6)

        for stage_key, stage_rec in telemetry.stage_costs.items():
            sub_step_list = []
            for sub_key, sub_rec in stage_rec.sub_steps.items():
                primary_model = sub_rec.models[0] if sub_rec.models else "unknown"
                prov = primary_model.split("/")[0] if "/" in primary_model else "unknown"
                mod = primary_model.split("/")[1] if "/" in primary_model else primary_model
                formula = sub_rec.formula_rate or BudgetManager.format_rate_formula(prov, mod)

                sub_step_list.append({
                    "sub_step": sub_rec.sub_step,
                    "display_name": sub_rec.display_name,
                    "capability": sub_rec.capability,
                    "calls_count": sub_rec.calls_count,
                    "input_tokens": sub_rec.input_tokens,
                    "output_tokens": sub_rec.output_tokens,
                    "total_tokens": sub_rec.total_tokens,
                    "cost_usd": round(sub_rec.cost_usd, 6),
                    "latency_ms": round(sub_rec.latency_ms, 1),
                    "models": sub_rec.models,
                    "is_actual": sub_rec.is_actual,
                    "cost_basis": sub_rec.cost_basis,
                    "formula_rate": formula,
                })

            stages_ledger.append({
                "stage": stage_rec.stage,
                "display_name": stage_rec.display_name,
                "calls_count": stage_rec.calls_count,
                "input_tokens": stage_rec.input_tokens,
                "output_tokens": stage_rec.output_tokens,
                "total_tokens": stage_rec.total_tokens,
                "cost_usd": round(stage_rec.cost_usd, 6),
                "latency_ms": round(stage_rec.latency_ms, 1),
                "models": stage_rec.models,
                "sub_steps": sub_step_list,
            })

        from app.core.config import settings
        fx = float(getattr(settings, "USD_TO_INR_RATE", 85.0))
        return {
            "summary": {
                "total_cost_usd": total_cost,
                "total_cost_inr_est": round(total_cost * fx, 2),
                "actual_cost_usd": actual_cost,
                "calculated_cost_usd": calc_cost,
                "has_actual_costs": telemetry.has_actual_costs,
                "all_costs_actual": telemetry.all_costs_actual,
                "total_tokens": total_in + total_out,
                "input_tokens": total_in,
                "output_tokens": total_out,
                "model_calls_count": total_calls,
                "total_latency_ms": round(telemetry.total_latency_ms or 0.0, 1),
                "cost_basis": telemetry.cost_basis,
                "models_used": telemetry.models_used,
            },
            "stages": stages_ledger,
            "agent_calls_count": len(telemetry.agent_calls),
        }


budget_manager = BudgetManager()
