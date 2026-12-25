"""
Dristik AI Payment & Razorpay Gateway Integration
Handles order creation, signature verification, and plan catalog management for India & global pricing.
"""
import hashlib
import hmac
import json
import logging
import time
import uuid
import httpx
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.config import settings
from app.domain.commercial.tiers import (
    CREDIT_LIST_PRICE_INR,
    CREDIT_LIST_PRICE_USD,
    CREDIT_PACKS,
    estimate_audit_quote,
    get_credit_pack,
    list_serialized_tiers,
)
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.identity.store import get_store
from app.payments.gst_billing import (
    current_gst_rate,
    gst_amount_inr,
    gst_enabled,
    gst_split,
    sac_code,
    seller_gstin,
    total_with_gst_inr,
)
from app.payments.razorpay import (
    PLANS_URL,
    SUBSCRIPTIONS_URL,
    configured_plan_id,
    payment_signature,
    subscription_signature,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/payments", tags=["Payments & Pricing"])

# ============================================================================
# Pricing Model & Catalog
# ============================================================================

AUDIT_PLANS = [
    {
        "id": "free_scan",
        "name": "Dristik Free Scan",
        "tier": "free_scan",
        "category": "one_time",
        "price_inr": 0,
        "price_display": "₹0",
        "price_usd": 0,
        "badge": "Free 1-Page Teaser",
        "description": "Instant single-page audit showing your Honest 3-Scores, top 3 bottlenecks, and 1 competitor insight.",
        "popular": False,
        "deliverables": [
            "1-Page Instant Diagnostic Crawl",
            "Honest 3-Scores: Human Experience, Google Search, AI Citation",
            "Top 3 Critical Bottlenecks identified",
            "1 Head-to-Head Competitor Insight",
            "Immediate CTA to unlock full 35-capability intelligence audit"
        ],
        "limits": {
            "max_pages": 1,
            "ai_scenarios": 1,
            "competitor_analysis": False,
            "remediation_code_patches": False,
            "executive_story_deck": False
        }
    },
    {
        "id": "starter",
        "name": "Dristik Starter",
        "tier": "starter",
        "category": "one_time",
        "price_inr": 1499,
        "price_display": "₹1,499",
        "price_usd": 19,
        "badge": "Entry Baseline",
        "description": "Essential crawl & technical baseline for early-stage sites and landing pages.",
        "popular": False,
        "deliverables": [
            "Up to 3 pages crawled & analyzed",
            "Core Technical SEO & Crawlability check",
            "Basic Content Clarity & Meta hygiene",
            "Initial GEO & AI Extractability Score",
            "Standard findings export",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ],
        "limits": {
            "max_pages": 3,
            "ai_scenarios": 1,
            "competitor_analysis": False,
            "remediation_code_patches": False,
            "executive_story_deck": False
        }
    },
    {
        "id": "professional",
        "name": "Dristik Professional",
        "tier": "professional",
        "category": "one_time",
        "price_inr": 3499,
        "price_display": "₹3,499",
        "price_usd": 49,
        "badge": "Growing Startups",
        "description": "Full-spectrum autonomous website intelligence with verified DOM evidence and 7/30/90-day remediation roadmap.",
        "popular": False,
        "deliverables": [
            "Full website crawl (up to 10 key pages)",
            "Deep Technical SEO + DOM Schema verification",
            "Content Intelligence & ICP Alignment",
            "Generative Engine Optimization (GEO) Readiness",
            "AI-Search Discoverability Matrix (Perplexity, GPT, Claude)",
            "UX/CRO Friction & Value Proposition scoring",
            "Concrete Evidence-Backed Findings with DOM locators",
            "7 / 30 / 90-Day Step-by-Step Remediation Roadmap",
            "Executive Story Report & Printable PDF",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ],
        "limits": {
            "max_pages": 10,
            "ai_scenarios": 3,
            "competitor_analysis": False,
            "remediation_code_patches": True,
            "executive_story_deck": True
        }
    },
    {
        "id": "diagnostic",
        "name": "Dristik Diagnostic Sprint",
        "tier": "diagnostic",
        "category": "one_time",
        "price_inr": 4999,
        "price_display": "₹4,999",
        "price_usd": 69,
        "badge": "Recommended Flagship",
        "description": "Full-spectrum autonomous website intelligence + Developer Patch Pack (ZIP) + Re-Query before/after citation readiness.",
        "popular": True,
        "deliverables": [
            "Full multi-page crawl with Evidence Graph 2.0 locators (15 pages)",
            "Theory of Constraints single bottleneck + 'What to ignore this month'",
            "The 6 Commercial Inquiries AI evaluation (Identity, ICP, Pricing, Alts, Trust, ROI)",
            "Re-Query Before → After Citation Readiness matrix with score gain",
            "Developer Patch Pack: schema.jsonld, metadata.html, semantic faq.html, llms.txt, robots.txt",
            "Character-safe copy assistant (Title 50-60, Meta 140-160, Hero 40-60w)",
            "Honest 3-Scores: Human, Google, AI Citation (Evidence-backed)",
            "WhatsApp-shareable C-suite 1-pager & Institutional printable deck",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ],
        "limits": {
            "max_pages": 15,
            "ai_scenarios": 6,
            "competitor_analysis": False,
            "remediation_code_patches": True,
            "executive_story_deck": True
        }
    },
    {
        "id": "business",
        "name": "Dristik Business Intelligence",
        "tier": "business",
        "category": "one_time",
        "price_inr": 9999,
        "price_display": "₹9,999",
        "price_usd": 129,
        "badge": "Growth & Scaleups",
        "description": "Deep 35-page competitive matrix, advanced AI evaluation, claim contradiction detection, and patch specifications.",
        "popular": False,
        "deliverables": [
            "Comprehensive deep crawl (up to 35 pages)",
            "3-Way Competitor Positioning & Market Gap Matrix",
            "Advanced Multi-Persona AI-Search Scenarios",
            "Cross-Page Claim & Pricing Contradiction Detection",
            "Direct Universal Remediation Patches (WordPress + GitHub PR ready)",
            "Consultant-Grade Strategy Presentation",
            "Before / After Remediation Validation Scan",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ],
        "limits": {
            "max_pages": 35,
            "ai_scenarios": 8,
            "competitor_analysis": True,
            "remediation_code_patches": True,
            "executive_story_deck": True
        }
    },
    {
        "id": "diagnostic_bakeoff",
        "name": "Competitor Intelligence & Bake-Off",
        "tier": "diagnostic_bakeoff",
        "category": "one_time",
        "price_inr": 14999,
        "price_display": "₹14,999",
        "price_usd": 189,
        "badge": "Sales Battlecard",
        "description": "Everything in Diagnostic Sprint + Head-to-Head 3-Competitor Bake-Off across all commercial queries.",
        "popular": False,
        "deliverables": [
            "Everything in Dristik Diagnostic Sprint (up to 50 pages)",
            "Head-to-head 3-Competitor Bake-Off on Commercial Questions",
            "Side-by-side sales comparative battlecard table (Who the AI answers for)",
            "Agency white-label PDF licensing (no Dristik branding)",
            "14-Day Post-Patch Re-Query Verification Scan included",
            "Direct analyst review & remediation architecture session",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ],
        "limits": {
            "max_pages": 50,
            "ai_scenarios": 12,
            "competitor_analysis": True,
            "remediation_code_patches": True,
            "executive_story_deck": True
        }
    },
    {
        "id": "growth",
        "name": "Growth Intelligence Platform",
        "tier": "growth",
        "category": "one_time",
        "price_inr": 24999,
        "price_display": "₹24,999",
        "price_usd": 319,
        "badge": "Mid-Market Hero",
        "description": "Comprehensive mid-market audit covering 100 pages, developer patch pack, executive story report, and historical comparison.",
        "popular": False,
        "deliverables": [
            "Deep site crawl (up to 100 pages)",
            "Full 5-competitor automated discovery and gap analysis",
            "AI search scenarios across ChatGPT, Perplexity, Gemini, Claude",
            "Developer remediation PR pack & live WordPress sync",
            "Executive presentation deck & business impact ROI attribution",
            "Historical comparison & delta scoring vs previous runs"
        ],
        "limits": {
            "max_pages": 100,
            "ai_scenarios": 15,
            "competitor_analysis": True,
            "remediation_code_patches": True,
            "executive_story_deck": True
        }
    },
    {
        "id": "enterprise",
        "name": "Dristik Enterprise Custom",
        "tier": "enterprise",
        "category": "one_time",
        "price_inr": 49999,
        "price_display": "₹49,999+",
        "price_usd": 649,
        "badge": "Enterprise & Portfolios",
        "description": "Large-scale intelligence matrix for high-traffic portals, enterprise governance, dedicated webhook feeds, and custom SLAs.",
        "popular": False,
        "deliverables": [
            "Enterprise-scale crawling (200+ pages across multiple subdomains)",
            "Custom intelligence vectors & ICP persona modeling",
            "Multi-market GEO readiness & global AI discoverability",
            "White-label executive board reports for clients/agencies",
            "Custom API integration, automated webhook feeds & GitHub PR pipelines",
            "Direct senior analyst review, architecture session & Enterprise SLA",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ],
        "limits": {
            "max_pages": 200,
            "ai_scenarios": 25,
            "competitor_analysis": True,
            "remediation_code_patches": True,
            "executive_story_deck": True
        }
    }
]

MONITORING_PLANS = [
    {
        "id": "monitoring-starter",
        "name": "Sentinel Radar",
        "tier": "starter_monitoring",
        "category": "recurring",
        "price_inr": 1499,
        "price_display": "₹1,499 / mo",
        "price_usd": 19,
        "billing_period": "month",
        "badge": "Bi-Weekly Radar",
        "description": "Continuous bi-weekly audits, regression alerts, and search health monitoring.",
        "deliverables": [
            "Bi-weekly autonomous website audits",
            "SEO & GEO regression detection alerts",
            "AI discoverability score tracking",
            "Change-log impact analysis",
            "Email executive summary digests"
        ]
    },
    {
        "id": "monthly_pulse",
        "name": "AI Citation Monitoring",
        "tier": "monthly_pulse",
        "category": "recurring",
        "price_inr": 3999,
        "price_display": "₹3,999 / mo",
        "price_usd": 49,
        "billing_period": "month",
        "popular": True,
        "badge": "Core Hero Retainer",
        "description": "20–40 saved commercial buyer prompts tracked continuously across ChatGPT & Perplexity with change-log diffs.",
        "deliverables": [
            "20–40 saved buyer prompts tracked across ChatGPT Search & Perplexity Pro",
            "Monthly crawl change-log diff (H1, meta, schema, pricing visibility)",
            "Citation readiness regression alerts & delta comparison vs last run",
            "Monthly strategic delta board digest",
            "WhatsApp & Email executive alerts",
            "Direct Commercial Purchase Receipt (Flat 0% Tax)"
        ]
    },
    {
        "id": "monitoring-growth",
        "name": "Intelligence Radar",
        "tier": "growth_monitoring",
        "category": "recurring",
        "price_inr": 7999,
        "price_display": "₹7,999 / mo",
        "price_usd": 99,
        "billing_period": "month",
        "popular": False,
        "badge": "Recommended Retainer",
        "description": "Weekly deep audits, AI search citation tracking, and competitive shift detection.",
        "deliverables": [
            "Weekly deep website & competitor scans",
            "Perplexity, ChatGPT & Claude citation tracking",
            "Real-time technical regression Slack/Email webhooks",
            "Monthly strategic executive roadmap update",
            "Continuous priority matrix alignment"
        ]
    },
    {
        "id": "monitoring-agency",
        "name": "Agency Multi-Domain Guard",
        "tier": "agency_monitoring",
        "category": "recurring",
        "price_inr": 14999,
        "price_display": "₹14,999 / mo",
        "price_usd": 189,
        "billing_period": "month",
        "badge": "Agencies & Portfolios",
        "description": "Multi-property real-time intelligence radar with white-label exports and priority engineering support.",
        "deliverables": [
            "Up to 5 client domains monitored continuously",
            "Custom AI search query benchmarking",
            "Automated pull-request ready remediation patches",
            "White-label client PDF export decks",
            "Dedicated Slack channel with Dristik AI specialists"
        ]
    },
    {
        "id": "monitoring-enterprise",
        "name": "Enterprise Continuous Monitoring",
        "tier": "enterprise_monitoring",
        "category": "recurring",
        "price_inr": 25000,
        "price_display": "₹25,000+ / mo",
        "price_usd": 329,
        "billing_period": "month",
        "badge": "Enterprise Mission Critical",
        "description": "High-frequency multi-domain monitoring, custom webhooks, dedicated Slack channel, and guaranteed SLA.",
        "deliverables": [
            "Unlimited subdomain continuous monitoring",
            "Real-time regression webhooks & automated GitHub PR generation",
            "Custom enterprise buyer query benchmarking",
            "Dedicated Slack channel and quarterly strategy reviews",
            "Guaranteed 99.9% uptime and enterprise SLA"
        ]
    }
]

# ============================================================================
# Request / Response Schemas
# ============================================================================

class CreateOrderRequest(BaseModel):
    plan_id: str = Field(..., description="ID of the plan or credit pack selected (e.g. pack_150, professional)")
    target_url: str = Field(default="https://dristik.ai", description="Target website URL to audit (optional for credit packs)")
    customer_name: Optional[str] = Field(default="Dristik Client")
    customer_email: Optional[str] = Field(default="client@example.com")
    customer_phone: Optional[str] = Field(default=None)
    company_name: Optional[str] = Field(default=None)
    gstin: Optional[str] = Field(default=None)
    org_id: Optional[str] = Field(default=None, description="Organization ID to credit on pack purchase")

class OrderResponse(BaseModel):
    order_id: str
    amount_inr: int
    amount_paise: int
    currency: str
    key_id: str
    plan_id: str
    plan_name: str
    target_url: str
    is_test_mode: bool
    gst_amount_inr: int = 0
    total_amount_inr: int
    upi_intent_url: str = ""
    upi_qr_data: str = ""
    sac_code: str = ""

class GstInvoiceRequest(BaseModel):
    order_id: str
    customer_name: str
    customer_email: str
    company_name: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None
    address: Optional[str] = None

class GstInvoiceResponse(BaseModel):
    invoice_number: str
    invoice_date: str
    sac_code: str
    order_id: str
    plan_name: str
    target_url: str
    base_amount_inr: int
    is_inter_state: bool
    cgst_amount_inr: int
    sgst_amount_inr: int
    igst_amount_inr: int
    total_amount_inr: int
    total_in_words: str
    seller_details: Dict[str, str]
    buyer_details: Dict[str, Any]


class VerifyPaymentRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    plan_id: str
    target_url: str = "https://dristik.ai"
    customer_email: Optional[str] = None
    org_id: Optional[str] = None

class AdminCreditGrantRequest(BaseModel):
    org_id: str
    credits: int = Field(..., gt=0, le=100000)
    note: str = "Admin credit grant"

class VoucherResponse(BaseModel):
    success: bool
    voucher_code: Optional[str] = None  # none when the purchase was credits
    plan_id: str
    plan_name: str
    target_url: str
    payment_id: str
    timestamp: float
    message: str
    credits_added: int = 0
    new_credit_balance: Optional[int] = None

from app.payments.store import get_payment_store, OrderRecord, SubscriptionRecord

# ============================================================================
# Endpoints
# ============================================================================

@router.get("/config")
def get_payment_config():
    """Returns Razorpay public key configuration and status."""
    has_keys = bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)
    return {
        "razorpay_key_id": settings.RAZORPAY_KEY_ID or "",
        "is_configured": has_keys,
        "is_test_mode": bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_ID.startswith("rzp_test_")),
        "currency": settings.RAZORPAY_CURRENCY,
        "brand_name": "Dristik AI",
        "brand_theme_color": "#06b6d4"
    }

def _depth_catalog() -> Dict[str, Any]:
    from app.domain.commercial.enterprise_packs import depth_catalog

    return depth_catalog()


@router.get("/tiers")
def get_audit_tiers():
    """Returns the 5 user-selectable audit tiers, credit pricing formula, and Razorpay credit top-up packs."""
    return {
        "tiers": list_serialized_tiers(),
        "credit_packs": CREDIT_PACKS,
        "credit_list_price_inr": CREDIT_LIST_PRICE_INR,
        "credit_list_price_usd": CREDIT_LIST_PRICE_USD,
        "formula": "required_credits = base_credits + (pages * credits_per_page); Enterprise: fixed page-pack price / credit price (₹100 per extra page, auto-upgrade when the next pack is cheaper)",
        "enforce_credits": bool(settings.ENFORCE_CREDITS),
        "currency": "INR",
        "audit_depths": _depth_catalog(),
    }


@router.get("/quote")
def get_audit_quote(
    tier_id: str = Query(default="basic", description="Audit tier: basic | starter | growth | premium | enterprise"),
    pages: int = Query(default=10, ge=1, le=10000, description="Number of pages to inspect"),
    audit_depth: str = Query(default="light", pattern="^(light|deep)$", description="light (tier price) or deep (+40%)"),
):
    """Returns live credit cost, INR/USD estimate, all-in COGS breakdown, and feature matrix for a tier + page count."""
    return estimate_audit_quote(tier_id, pages, audit_depth=audit_depth)


@router.get("/credits/balance")
def get_org_credit_balance(
    limit: int = Query(default=25, ge=1, le=200),
    user: UserIdentity = Depends(get_current_user),
):
    """Returns the authenticated organization's current credit balance and recent ledger entries."""
    id_store = get_store()
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    is_admin = role == "system_admin" or bool(getattr(user, "is_system", False))
    return {
        "org_id": user.org_id,
        "credit_balance": id_store.get_credit_balance(user.org_id),
        "enforce_credits": bool(settings.ENFORCE_CREDITS),
        "admin_bypass": is_admin,
        "ledger": id_store.list_credit_ledger(user.org_id, limit=limit),
        "credit_packs": CREDIT_PACKS,
    }


@router.get("/history")
def get_billing_history(
    limit: int = Query(default=50, ge=1, le=200),
    user: UserIdentity = Depends(get_current_user),
):
    """Returns the authenticated organization's past payment orders and credit ledger transactions."""
    id_store = get_store()
    orders = [o.model_dump() for o in get_payment_store().list_orders(user.org_id, limit=limit)]
    transactions = id_store.list_credit_ledger(user.org_id, limit=limit)
    return {
        "org_id": user.org_id,
        "credit_balance": id_store.get_credit_balance(user.org_id),
        "orders": orders,
        "credit_transactions": transactions,
    }


@router.post("/credits/admin-grant")
def admin_grant_credits(
    req: AdminCreditGrantRequest,
    user: UserIdentity = Depends(require_permission("system:manage")),
):
    """System-admin endpoint to grant credits to an organization for testing or enterprise invoicing."""
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    if role != "system_admin" and not getattr(user, "is_system", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only system_admin can grant credits.")
    id_store = get_store()
    if not id_store.get_organization(req.org_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{req.org_id}' not found.")
    new_bal = id_store.add_credits(
        req.org_id,
        req.credits,
        entry_type="ADMIN_ADJUST",
        reference_id=f"admin_{uuid.uuid4().hex[:10]}",
        note=req.note,
    )
    return {"org_id": req.org_id, "credits_added": req.credits, "new_credit_balance": new_bal}


# Structured, enforced limits for each monitoring plan (app/domain/commercial/plan_limits.py is the source).
from app.domain.commercial.plan_limits import MONITORING_LIMITS as _MONITORING_LIMITS  # noqa: E402

for _plan in MONITORING_PLANS:
    _plan["limits"] = dict(_MONITORING_LIMITS[_plan["id"]])


@router.get("/plans")
def get_plans():
    """Returns the full catalog of Dristik audit tiers, credit packs, and continuous monitoring plans."""
    from app.commercial.plans import PLANNING_NOTE, SUBSCRIPTION_HYPOTHESES

    return {
        "audit_tiers": list_serialized_tiers(),
        "credit_packs": CREDIT_PACKS,
        "audit_depths": _depth_catalog(),
        "one_time_audits": AUDIT_PLANS,
        "continuous_monitoring": MONITORING_PLANS,
        "subscription_hypotheses": SUBSCRIPTION_HYPOTHESES,
        "subscription_hypotheses_note": PLANNING_NOTE,
        "default_flagship": "premium",
        "currency": "INR",
        "gst_rate": current_gst_rate(),
        "value_proposition": "Investigates your website like a dedicated cross-functional team of technical, SEO, GEO, AI-search, and business analysts—with verified evidence for every conclusion."
    }

def _addon_plans() -> List[Dict[str, Any]]:
    from app.domain.commercial.execution_addons import list_execution_addons
    return [
        {
            "id": a["id"],
            "name": a["name"],
            "price_inr": int(a["price_inr"]),
            "credits": int(a["included_credits"]),
            "category": a["category"],
        }
        for a in list_execution_addons()
    ]


def _all_purchasable_plans():
    return AUDIT_PLANS + MONITORING_PLANS + CREDIT_PACKS + _addon_plans()


def _credit_purchase(plan_id: str) -> Optional[Dict[str, Any]]:
    """The credit pack or execution add-on behind a plan id; both put credits in the wallet when paid."""
    return get_credit_pack(plan_id) or next((a for a in _addon_plans() if a["id"] == plan_id), None)


@router.post("/create-order", response_model=OrderResponse)
async def create_order(req: CreateOrderRequest, user: UserIdentity = Depends(get_current_user)):
    """
    Creates a Razorpay Order ID.
    Communicates directly with the live Razorpay Orders API.
    Fails closed if payment gateway is not configured or if the gateway returns an error.
    """
    # Find matching plan, credit pack, or execution add-on SKU
    all_plans = _all_purchasable_plans()
    plan = next((p for p in all_plans if p["id"] == req.plan_id), None)
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plan or credit pack '{req.plan_id}' not found in catalog."
        )

    base_price = plan["price_inr"]
    # 18% GST on top when the seller is GST-registered (SELLER_GSTIN set); 0% otherwise.
    total_inr = total_with_gst_inr(base_price)
    total_paise = total_inr * 100

    # Live Razorpay Gateway Execution
    if settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET:
        try:
            async with httpx.AsyncClient() as client:
                res = await client.post(
                    "https://api.razorpay.com/v1/orders",
                    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                    json={
                        "amount": total_paise,
                        "currency": "INR",
                        "receipt": f"dristik_rcpt_{int(time.time())}_{uuid.uuid4().hex[:6]}",
                        "notes": {
                            "plan_id": plan["id"],
                            "target_url": req.target_url,
                            "customer_email": req.customer_email or "",
                            "company": req.company_name or ""
                        }
                    },
                    timeout=10.0
                )
                if res.status_code in (200, 201):
                    data = res.json()
                    order_id = data["id"]
                    upi_intent = _upi_intent(total_inr, order_id)
                    
                    # Persist verified order in payment store
                    order_rec = OrderRecord(
                        order_id=order_id,
                        plan_id=plan["id"],
                        plan_name=plan["name"],
                        amount_inr=base_price,
                        amount_paise=total_paise,
                        currency="INR",
                        target_url=req.target_url,
                        customer_name=req.customer_name,
                        customer_email=req.customer_email,
                        company_name=req.company_name,
                        gstin=req.gstin,
                        org_id=user.org_id,
                        status="created"
                    )
                    get_payment_store().save_order(order_rec)

                    return OrderResponse(
                        order_id=order_id,
                        amount_inr=base_price,
                        amount_paise=total_paise,
                        currency="INR",
                        key_id=settings.RAZORPAY_KEY_ID,
                        plan_id=plan["id"],
                        plan_name=plan["name"],
                        target_url=req.target_url,
                        is_test_mode=settings.RAZORPAY_KEY_ID.startswith("rzp_test_"),
                        gst_amount_inr=gst_amount_inr(base_price, req.gstin),
                        total_amount_inr=total_inr,
                        upi_intent_url=upi_intent or "",
                        upi_qr_data=upi_intent or "",
                        sac_code=sac_code()
                    )
                else:
                    logger.warning("Razorpay order creation failed with HTTP %s", res.status_code)
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"PAYMENT_FAILED: The payment gateway rejected the order (HTTP {res.status_code}). Please try again."
                    )
        except HTTPException:
            raise
        except Exception as e:
            logger.warning("Razorpay gateway error: %s", type(e).__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="PAYMENT_FAILED: Could not reach the payment gateway. Please try again."
            )

    # If test mode is explicitly allowed in non-production environments
    if settings.ALLOW_PAYMENT_TEST_MOCKS and settings.ENVIRONMENT.lower() != "production":
        mock_order_id = f"order_test_{uuid.uuid4().hex[:12]}"
        order_rec = OrderRecord(
            order_id=mock_order_id,
            plan_id=plan["id"],
            plan_name=plan["name"],
            amount_inr=base_price,
            amount_paise=total_paise,
            currency="INR",
            target_url=req.target_url,
            customer_name=req.customer_name,
            customer_email=req.customer_email,
            company_name=req.company_name,
            gstin=req.gstin,
            org_id=user.org_id,
            status="created"
        )
        get_payment_store().save_order(order_rec)

        upi_intent = _upi_intent(total_inr, mock_order_id)
        return OrderResponse(
            order_id=mock_order_id,
            amount_inr=base_price,
            amount_paise=total_paise,
            currency="INR",
            key_id="rzp_test_mock_isolated",
            plan_id=plan["id"],
            plan_name=plan["name"],
            target_url=req.target_url,
            is_test_mode=True,
            gst_amount_inr=gst_amount_inr(base_price, req.gstin),
            total_amount_inr=total_inr,
            upi_intent_url=upi_intent or "",
            upi_qr_data=upi_intent or "",
            sac_code=sac_code()
        )

    # Fail closed: No Razorpay credentials configured
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="PAYMENT_NOT_CONFIGURED: Razorpay payment gateway credentials are not configured on this server."
    )

@router.post("/verify-payment", response_model=VoucherResponse)
def verify_payment(req: VerifyPaymentRequest):
    """
    Verifies Razorpay HMAC signature against persisted order records.
    Never accepts unverified signatures or mock payment IDs in production.
    Returns a verified Dristik Audit Voucher entitlement.
    """
    store = get_payment_store()
    persisted_order = store.get_order(req.razorpay_order_id)

    # If test mode is explicitly allowed in non-production environments
    is_test_env = settings.ALLOW_PAYMENT_TEST_MOCKS and settings.ENVIRONMENT.lower() != "production"

    if not persisted_order:
        if not is_test_env:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="PAYMENT_VERIFICATION_FAILED: Order ID does not match any active persisted order."
            )

    all_plans = _all_purchasable_plans()
    plan = next((p for p in all_plans if p["id"] == req.plan_id), None)
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plan or credit pack '{req.plan_id}' not found in catalog."
        )

    if persisted_order and persisted_order.plan_id != req.plan_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"PAYMENT_VERIFICATION_FAILED: Verified order is for plan '{persisted_order.plan_id}', not '{req.plan_id}'."
        )

    # Check for prohibited mock signatures
    if req.razorpay_signature.startswith("mock_sig_") or req.razorpay_payment_id.startswith("pay_mock_"):
        if not is_test_env:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="PAYMENT_VERIFICATION_FAILED: Mock signatures and simulated payments are strictly prohibited in production."
            )

    # HMAC Signature Verification
    if settings.RAZORPAY_KEY_SECRET:
        generated_signature = payment_signature(
            settings.RAZORPAY_KEY_SECRET,
            req.razorpay_order_id,
            req.razorpay_payment_id,
        )

        if not hmac.compare_digest(generated_signature.encode(), req.razorpay_signature.encode("utf-8", "replace")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="PAYMENT_VERIFICATION_FAILED: Razorpay HMAC payment signature verification failed."
            )
    else:
        if not is_test_env:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="PAYMENT_NOT_CONFIGURED: RAZORPAY_KEY_SECRET is not configured for signature verification."
            )

    # Credits always go to the organization that created the order. A client-supplied
    # org_id is honoured only for unpersisted test-mode orders outside production.
    credit_org = persisted_order.org_id if persisted_order else (req.org_id if is_test_env else None)
    if not persisted_order:
        store.save_order(OrderRecord(
            order_id=req.razorpay_order_id, plan_id=plan["id"], plan_name=plan["name"],
            amount_inr=int(plan["price_inr"]), amount_paise=total_with_gst_inr(int(plan["price_inr"])) * 100,
            target_url=req.target_url, org_id=credit_org, status="created",
        ))
    voucher, credits_added, new_balance = _fulfil_order(
        req.razorpay_order_id, req.razorpay_payment_id, req.razorpay_signature,
        target_url=req.target_url, org_id=credit_org,
    )

    return VoucherResponse(
        success=True,
        voucher_code=voucher.voucher_code if voucher else None,
        plan_id=req.plan_id,
        plan_name=plan["name"],
        target_url=req.target_url,
        payment_id=req.razorpay_payment_id,
        timestamp=voucher.created_at if voucher else time.time(),
        message=(
            f"Payment verified! {credits_added} credits added to your workspace."
            if credits_added > 0
            else "Payment verified successfully. Dristik Intelligence Audit unlocked!"
        ),
        credits_added=credits_added,
        new_credit_balance=new_balance,
    )

@router.post("/invoice", response_model=GstInvoiceResponse)
def generate_gst_invoice(req: GstInvoiceRequest, user: UserIdentity = Depends(get_current_user)):
    """
    Generates a formal Commercial Purchase Receipt for business expense accounting.
    Exempt / Unregistered under Section 22 of CGST Act (0% GST charged).
    Must originate from a verified persisted order record.
    """
    store = get_payment_store()
    order = store.get_order(req.order_id)

    # Invoices contain customer details: only the ordering organization may read them.
    from app.identity.authorizer import Authorizer
    if order and not Authorizer.is_system(user) and order.org_id != getattr(user, "org_id", None):
        order = None
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"INVOICE_DATA_UNAVAILABLE: No verified order found for order ID '{req.order_id}'."
        )

    all_plans = AUDIT_PLANS + MONITORING_PLANS
    plan = next((p for p in all_plans if p["id"] == order.plan_id), None)
    plan_name = plan["name"] if plan else order.plan_name
    base_inr = order.amount_inr
    # GST actually charged on this order (what Razorpay collected minus the base price).
    gst_inr = max(0, int(order.amount_paise) // 100 - int(base_inr))
    split = gst_split(base_inr, gst_inr, buyer_gstin=req.gstin or order.gstin, state_code=req.state_code)
    total_inr = int(base_inr) + gst_inr
    registered = gst_inr > 0 and gst_enabled()

    inv_num = f"{'INV' if registered else 'RCPT'}-DRK-{time.strftime('%Y')}-{uuid.uuid4().hex[:6].upper()}"
    inv_date = time.strftime("%d-%m-%Y")

    return GstInvoiceResponse(
        invoice_number=inv_num,
        invoice_date=inv_date,
        sac_code=sac_code() if registered else "",
        order_id=order.order_id,
        plan_name=plan_name,
        target_url=order.target_url,
        base_amount_inr=base_inr,
        is_inter_state=split["is_inter_state"],
        cgst_amount_inr=split["cgst"],
        sgst_amount_inr=split["sgst"],
        igst_amount_inr=split["igst"],
        total_amount_inr=total_inr,
        total_in_words=f"INR {total_inr:,} Only",
        seller_details=(
            {
                "legal_name": settings.SELLER_LEGAL_NAME,
                "gstin": seller_gstin(),
                "tax_status": "GST registered · 18% GST charged",
                "receipt_type": "Tax Invoice",
                "jurisdiction": "India",
                "address": settings.SELLER_ADDRESS,
            }
            if registered
            else {
                "legal_name": "Dristik AI (Independent Software Studio)",
                "tax_status": "Exempt / Unregistered under Section 22 of CGST Act · 0% GST Charged",
                "receipt_type": "Commercial Purchase & Expense Receipt",
                "jurisdiction": "India",
                "address": "Bangalore, Karnataka, India",
            }
        ),
        buyer_details={
            "customer_name": req.customer_name or order.customer_name or "Valued Customer",
            "customer_email": req.customer_email or order.customer_email or "",
            "company_name": req.company_name or order.company_name or req.customer_name or "Commercial Customer",
            "tax_id": req.gstin or order.gstin or "B2B / Direct Customer",
            "state_code": req.state_code or "General",
            "address": req.address or "India"
        }
    )


def _upi_intent(total_inr: int, order_ref: str) -> Optional[str]:
    """UPI intent only when a real payee VPA is configured; never a hardcoded address."""
    vpa = (getattr(settings, "RAZORPAY_UPI_VPA", None) or "").strip()
    if not vpa:
        return None
    from urllib.parse import quote
    return f"upi://pay?pa={quote(vpa)}&pn=Dristik+AI&am={total_inr}&cu=INR&tn={quote(order_ref)}"


def _fulfil_order(order_id: str, payment_id: str, signature: str, *, target_url: Optional[str], org_id: Optional[str]):
    """Mark an order paid, then grant its credits or issue its voucher, exactly once.

    A purchase of credits gives credits only; any other plan gives a voucher.

    Shared by the browser verification callback and the Razorpay webhook. Credits use
    the payment id as the ledger reference, so a replay never grants them twice.
    """
    store = get_payment_store()
    order, _newly_paid = store.mark_order_paid_once(order_id, payment_id, signature)
    if order is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PAYMENT_VERIFICATION_FAILED: Unknown order.")
    if order.status == "refunded":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="PAYMENT_REFUNDED: This payment was refunded.")
    all_plans = _all_purchasable_plans()
    plan = next((p for p in all_plans if p["id"] == order.plan_id), None) or {}
    credits_added = 0
    new_balance: Optional[int] = None
    purchase = _credit_purchase(order.plan_id)
    voucher = None if purchase else store.issue_voucher(
        order_id=order_id,
        plan_id=order.plan_id,
        target_url=target_url or order.target_url,
        payment_id=payment_id,
        max_pages=(plan.get("limits") or {}).get("max_pages", 1),
    )
    credit_org = org_id or order.org_id
    if purchase and credit_org:
        credits_added = int(purchase["credits"])
        new_balance = get_store().add_credits(
            credit_org,
            credits_added,
            entry_type="PURCHASE",
            reference_id=payment_id,
            note=f"Razorpay purchase: {purchase['name']} ({credits_added} credits)",
        )
    return voucher, credits_added, new_balance


@router.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    """Razorpay webhook: signature-verified, idempotent, and the source of truth for paid orders.

    Configure the webhook in the Razorpay dashboard for `payment.captured`, `order.paid`,
    `refund.processed` and the `subscription.*` events with the secret in RAZORPAY_WEBHOOK_SECRET.
    """
    secret = (settings.RAZORPAY_WEBHOOK_SECRET or "").strip()
    if not secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Razorpay webhooks are not configured.")
    body = await request.body()
    supplied = request.headers.get("x-razorpay-signature", "")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not supplied or not hmac.compare_digest(expected.encode(), supplied.encode("utf-8", "replace")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook signature.")
    try:
        event = json.loads(body.decode("utf-8"))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Malformed webhook payload.")

    event_type = str(event.get("event") or "")
    event_id = request.headers.get("x-razorpay-event-id") or hashlib.sha256(body).hexdigest()
    store = get_payment_store()
    if store.webhook_event_seen("razorpay", event_id):
        return {"ok": True, "duplicate": True}
    result = await run_in_threadpool(_process_razorpay_event, event, event_type)
    # Recorded only once it worked: if granting the credits fails, Razorpay's retry of the same event must
    # not be dropped as a duplicate. Granting is idempotent, so a parallel delivery is harmless.
    store.record_webhook_event("razorpay", event_id, event_type)
    return result


def _process_razorpay_event(event: Dict[str, Any], event_type: str) -> Dict[str, Any]:
    store = get_payment_store()
    # Razorpay reports a completed refund as refund.processed.
    if event_type in ("refund.processed", "payment.refunded"):
        return _handle_refund_webhook(event, store)

    if event_type.startswith("subscription."):
        return _handle_subscription_webhook(event_type, event, store)

    if event_type not in ("payment.captured", "order.paid"):
        return {"ok": True, "ignored": event_type}
    payload = event.get("payload") or {}
    payment = ((payload.get("payment") or {}).get("entity")) or {}
    order_entity = ((payload.get("order") or {}).get("entity")) or {}
    order_id = payment.get("order_id") or order_entity.get("id")
    payment_id = payment.get("id")
    if not order_id or not payment_id:
        return {"ok": True, "ignored": "missing_ids"}
    order = store.get_order(order_id)
    if order is None:
        logger.warning("Razorpay webhook for unknown order %s", order_id)
        return {"ok": True, "ignored": "unknown_order"}
    amount = payment.get("amount") or order_entity.get("amount_paid")
    if amount is not None and int(amount) != int(order.amount_paise):
        logger.error("Razorpay webhook amount mismatch for order %s", order_id)
        return {"ok": True, "ignored": "amount_mismatch"}
    if order.status == "refunded":
        return {"ok": True, "ignored": "refunded"}
    _voucher, credits_added, _balance = _fulfil_order(order_id, payment_id, "webhook", target_url=None, org_id=None)
    return {"ok": True, "order_id": order_id, "credits_added": credits_added}


def _handle_refund_webhook(event: Dict[str, Any], store) -> Dict[str, Any]:
    """A full refund takes back what the payment bought. A partial refund is left for a person to settle."""
    payload = event.get("payload") or {}
    refund = ((payload.get("refund") or {}).get("entity")) or {}
    payment = ((payload.get("payment") or {}).get("entity")) or {}
    payment_id = payment.get("id") or refund.get("payment_id")
    if not payment_id:
        return {"ok": True, "ignored": "missing_payment_id"}
    order = store.order_for_payment(payment_id)
    if order is None:
        return {"ok": True, "refunded": False, "payment_id": payment_id}
    returned = payment.get("amount_refunded") or refund.get("amount")
    if returned is not None and int(returned) < int(order.amount_paise):
        logger.warning("Partial refund on order %s: settle its credits or voucher by hand", order.order_id)
        return {"ok": True, "refunded": False, "partial": True, "payment_id": payment_id}
    store.mark_order_refunded(payment_id)
    credits_removed = 0
    purchase = _credit_purchase(order.plan_id)
    if purchase and order.org_id:
        credits_removed = get_store().take_back_credits(
            order.org_id, int(purchase["credits"]), reference_id=payment_id,
            note=f"Refunded purchase: {purchase['name']}",
        )
    return {"ok": True, "refunded": True, "payment_id": payment_id, "credits_removed": credits_removed}


_SUB_EVENT_STATUS = {
    "subscription.authenticated": "authenticated",
    "subscription.activated": "active",
    "subscription.charged": "active",
    "subscription.pending": "pending",
    "subscription.halted": "halted",
    "subscription.cancelled": "cancelled",
    "subscription.completed": "completed",
}


_SUB_FINAL = ("cancelled", "completed")


def _handle_subscription_webhook(event_type: str, event: dict, store) -> dict:
    mapped = _SUB_EVENT_STATUS.get(event_type)
    if not mapped:
        return {"ok": True, "ignored": event_type}
    payload = event.get("payload") or {}
    sub_entity = ((payload.get("subscription") or {}).get("entity")) or {}
    payment = ((payload.get("payment") or {}).get("entity")) or {}
    sub_id = sub_entity.get("id")
    if not sub_id:
        return {"ok": True, "ignored": "missing_subscription_id"}
    existing = store.get_subscription(sub_id)
    if existing is None:
        logger.warning("Razorpay webhook %s for unknown subscription %s", event_type, sub_id)
        return {"ok": True, "ignored": "unknown_subscription"}

    if existing.status in _SUB_FINAL and mapped not in _SUB_FINAL and event_type != "subscription.charged":
        # Razorpay does not promise order of delivery: a late "activated" must not revive a finished plan.
        return {"ok": True, "ignored": "subscription_finished", "subscription_id": sub_id}
    if existing.status in _SUB_FINAL:
        mapped = existing.status

    current_start = sub_entity.get("current_start")
    current_end = sub_entity.get("current_end")
    payment_id = payment.get("id")
    updated = store.update_subscription(
        sub_id,
        status=mapped,
        current_start=float(current_start) if current_start else None,
        current_end=float(current_end) if current_end else None,
        cancelled_at=time.time() if mapped == "cancelled" else None,
        latest_payment_id=payment_id,
    )
    credits_added = 0
    if event_type == "subscription.charged" and updated and updated.org_id:
        from app.domain.commercial.plan_limits import MONITORING_LIMITS

        lim = MONITORING_LIMITS.get(updated.plan_id) or {}
        included_audits = int(lim.get("included_audits_per_month") or 0)
        if included_audits > 0:
            credits_added = included_audits * 10
            get_store().add_credits(
                updated.org_id,
                credits_added,
                entry_type="subscription_renewal",
                reference_id=payment_id or sub_id,
                note=f"Razorpay subscription renewal: {updated.plan_name}",
            )
    return {"ok": True, "subscription_id": sub_id, "status": mapped, "credits_added": credits_added}


class CreateSubscriptionRequest(BaseModel):
    plan_id: str = Field(..., description="Monitoring plan ID (e.g. monitoring-starter, monitoring-growth)")
    total_count: int = Field(default=120, ge=1, le=120, description="Billing cycles (months)")
    customer_email: Optional[str] = None
    customer_name: Optional[str] = None


class VerifySubscriptionRequest(BaseModel):
    razorpay_payment_id: str
    razorpay_signature: str


class CancelSubscriptionRequest(BaseModel):
    cancel_at_cycle_end: bool = True


async def _ensure_razorpay_plan(client: httpx.AsyncClient, plan: dict, total_paise: int, store) -> str:
    env_id = configured_plan_id(plan["id"])
    if env_id:
        return env_id
    cache_key = f"{plan['id']}:{total_paise}:INR:monthly"
    cached = store.get_cached_razorpay_plan_id(cache_key)
    if cached:
        return cached
    res = await client.post(
        PLANS_URL,
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
        json={
            "period": "monthly",
            "interval": 1,
            "item": {
                "name": f"Dristik {plan['name']}",
                "amount": total_paise,
                "currency": "INR",
                "description": plan.get("description") or f"{plan['name']} monthly monitoring plan",
            },
        },
        timeout=10.0,
    )
    if res.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail=f"PAYMENT_GATEWAY_ERROR: Razorpay Plan creation failed ({res.status_code}).")
    rzp_plan_id = res.json()["id"]
    store.save_razorpay_plan_id(cache_key, rzp_plan_id)
    return rzp_plan_id


@router.get("/subscriptions")
def list_subscriptions(user: UserIdentity = Depends(get_current_user)):
    """Current active Razorpay subscription and subscription history for the organisation."""
    store = get_payment_store()
    active = store.active_subscription(user.org_id)
    items = store.list_subscriptions(user.org_id, limit=20)
    return {
        "org_id": user.org_id,
        "provider": "razorpay",
        "configured": bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET),
        "active": active.model_dump() if active else None,
        "subscriptions": [s.model_dump() for s in items],
    }


@router.post("/subscriptions")
async def create_subscription(req: CreateSubscriptionRequest, user: UserIdentity = Depends(require_permission("billing:manage"))):
    """Create a recurring monthly Razorpay Subscription for a monitoring plan."""
    plan = next((p for p in MONITORING_PLANS if p["id"] == req.plan_id), None)
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Monitoring plan '{req.plan_id}' not found. Only monthly monitoring plans support recurring subscriptions.",
        )
    if not (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PAYMENT_GATEWAY_NOT_CONFIGURED: Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET to create subscriptions.",
        )

    base_price = int(plan["price_inr"])
    total_inr = total_with_gst_inr(base_price)
    total_paise = total_inr * 100
    store = get_payment_store()
    running = store.active_subscription(user.org_id)
    if running is not None and running.status != "cancelled" and not running.cancel_at_cycle_end:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"SUBSCRIPTION_EXISTS: {running.plan_name} is already active. Cancel it before starting another, so you are not billed twice.",
        )

    try:
        async with httpx.AsyncClient() as client:
            rzp_plan_id = await _ensure_razorpay_plan(client, plan, total_paise, store)
            res = await client.post(
                SUBSCRIPTIONS_URL,
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                json={
                    "plan_id": rzp_plan_id,
                    "total_count": req.total_count,
                    "customer_notify": 1,
                    "notes": {
                        "org_id": user.org_id,
                        "plan_id": plan["id"],
                        "customer_email": req.customer_email or user.email,
                        "customer_name": req.customer_name or user.full_name,
                    },
                },
                timeout=10.0,
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Razorpay subscription creation failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"PAYMENT_GATEWAY_ERROR: {exc}") from exc

    if res.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail=f"PAYMENT_GATEWAY_ERROR: Razorpay rejected subscription ({res.status_code}).")

    data = res.json()
    sub = SubscriptionRecord(
        subscription_id=data["id"],
        org_id=user.org_id,
        plan_id=plan["id"],
        plan_name=plan["name"],
        razorpay_plan_id=rzp_plan_id,
        status=str(data.get("status") or "created"),
        amount_inr=base_price,
        amount_paise=total_paise,
        currency="INR",
        short_url=data.get("short_url"),
        current_start=float(data["current_start"]) if data.get("current_start") else None,
        current_end=float(data["current_end"]) if data.get("current_end") else None,
    )
    store.save_subscription(sub)
    return {
        **sub.model_dump(),
        "key_id": settings.RAZORPAY_KEY_ID,
        "gst_amount_inr": gst_amount_inr(base_price),
        "total_amount_inr": total_inr,
    }


@router.post("/subscriptions/{subscription_id}/verify")
def verify_subscription(
    subscription_id: str,
    req: VerifySubscriptionRequest,
    user: UserIdentity = Depends(get_current_user),
):
    """Verify Razorpay Checkout callback signature for a recurring subscription."""
    store = get_payment_store()
    sub = store.get_subscription(subscription_id)
    if not sub or sub.org_id != user.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found.")
    secret = (settings.RAZORPAY_KEY_SECRET or "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail="PAYMENT_GATEWAY_NOT_CONFIGURED")
    expected = subscription_signature(secret, req.razorpay_payment_id, subscription_id)
    if not hmac.compare_digest(expected, req.razorpay_signature):
        raise HTTPException(status_code=400, detail="PAYMENT_VERIFICATION_FAILED: Invalid Razorpay subscription signature.")
    if sub.status in _SUB_FINAL or sub.latest_payment_id == req.razorpay_payment_id:
        # The same signature stays valid for ever: replaying it must not revive or extend a plan.
        return {"ok": True, "subscription": sub.model_dump()}
    now = time.time()
    updated = store.update_subscription(
        subscription_id,
        status="active",
        current_start=sub.current_start or now,
        current_end=sub.current_end or (now + 31 * 86400),
        latest_payment_id=req.razorpay_payment_id,
    )
    return {"ok": True, "subscription": updated.model_dump() if updated else sub.model_dump()}


@router.post("/subscriptions/{subscription_id}/cancel")
async def cancel_subscription(
    subscription_id: str,
    req: CancelSubscriptionRequest = CancelSubscriptionRequest(),
    user: UserIdentity = Depends(require_permission("billing:manage")),
):
    """Cancel a Razorpay recurring subscription (at cycle end by default, or immediately)."""
    store = get_payment_store()
    sub = store.get_subscription(subscription_id)
    if not sub or sub.org_id != user.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found.")
    if sub.status in ("cancelled", "completed"):
        return {"ok": True, "subscription": sub.model_dump()}

    if settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET:
        try:
            async with httpx.AsyncClient() as client:
                res = await client.post(
                    f"{SUBSCRIPTIONS_URL}/{subscription_id}/cancel",
                    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                    json={"cancel_at_cycle_end": 1 if req.cancel_at_cycle_end else 0},
                    timeout=10.0,
                )
        except Exception as exc:
            logger.error("Razorpay subscription cancel failed: %s", exc)
            raise HTTPException(status_code=502, detail=f"PAYMENT_GATEWAY_ERROR: {exc}") from exc
        if res.status_code not in (200, 201):
            raise HTTPException(status_code=502, detail=f"PAYMENT_GATEWAY_ERROR: Razorpay cancel failed ({res.status_code}).")

    updated = store.update_subscription(
        subscription_id,
        # A checkout that was never paid has no cycle to finish.
        status=sub.status if req.cancel_at_cycle_end else "cancelled",
        cancel_at_cycle_end=req.cancel_at_cycle_end,
        cancelled_at=time.time(),
    )
    return {"ok": True, "subscription": updated.model_dump() if updated else sub.model_dump()}


@router.get("/usage")
def plan_usage(user: UserIdentity = Depends(get_current_user)):
    """The organisation's plan, its limits, what is used this month and what is left."""
    from app.domain.commercial import plan_limits

    return plan_limits.usage(user.org_id)
