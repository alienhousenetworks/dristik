"""Canonical Evidence-Backed Business-Model Classifier.

Single source of truth for classifying the audited business across SEO, CRO,
AEO, and GEO.

Key invariants:
- Supports all 12 canonical business models (including UNKNOWN_MIXED).
- Evaluates structured multi-signal evidence (Product/Offer/Course/LocalBusiness
  schema, product pages, cart/checkout, subscription mechanics, SaaS pricing/app,
  booking UI, course enrollment, location/service info, business descriptions,
  and user-confirmed business type).
- Never uses a single weak keyword as conclusive evidence.
- Never suppresses ECOMMERCE_D2C merely because a /contact page exists.
- Keeps ``confidence = None`` until a calibrated empirical scoring model is
  defined (never emits arbitrary sample weights as calibrated confidence).
"""
from __future__ import annotations

import hashlib
import re
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field


class CanonicalBusinessModel(str, Enum):
    ECOMMERCE_D2C = "ECOMMERCE_D2C"
    B2B_SAAS = "B2B_SAAS"
    SUBSCRIPTION = "SUBSCRIPTION"
    MARKETPLACE = "MARKETPLACE"
    B2B_COMMERCE = "B2B_COMMERCE"
    DIGITAL_PRODUCTS = "DIGITAL_PRODUCTS"
    LOCAL_BUSINESS = "LOCAL_BUSINESS"
    PROFESSIONAL_SERVICES = "PROFESSIONAL_SERVICES"
    LEAD_GENERATION = "LEAD_GENERATION"
    PUBLISHER_MEDIA = "PUBLISHER_MEDIA"
    EDUCATION = "EDUCATION"
    BOOKING_APPOINTMENT = "BOOKING_APPOINTMENT"
    FINANCIAL_SERVICES = "FINANCIAL_SERVICES"
    UNKNOWN_MIXED = "UNKNOWN_MIXED"


COMMERCE_MODELS = frozenset({
    CanonicalBusinessModel.ECOMMERCE_D2C,
    CanonicalBusinessModel.MARKETPLACE,
    CanonicalBusinessModel.SUBSCRIPTION,
    CanonicalBusinessModel.B2B_COMMERCE,
    CanonicalBusinessModel.DIGITAL_PRODUCTS,
})


def is_commerce_model(model: Optional[CanonicalBusinessModel]) -> bool:
    return model in COMMERCE_MODELS if model is not None else False


def has_commerce_component(classification: Optional["BusinessModelClassification"]) -> bool:
    if classification is None:
        return False
    if is_commerce_model(classification.primary_model):
        return True
    return any(is_commerce_model(m) for m in (classification.secondary_models or []))


COMMERCE_MODEL_REQUIREMENTS: Dict[CanonicalBusinessModel, Dict[str, List[str]]] = {
    CanonicalBusinessModel.ECOMMERCE_D2C: {
        "required_checks": ["product_discovery", "variants", "fulfillment_shipping", "returns_policy"],
        "question_categories": ["discovery", "comparison", "specification", "compatibility", "purchase", "delivery", "returns", "support", "post_purchase"],
    },
    CanonicalBusinessModel.MARKETPLACE: {
        "required_checks": ["seller_identity", "seller_ratings", "duplicate_listings", "seller_fulfillment", "buyer_protection"],
        "question_categories": ["discovery", "comparison", "specification", "purchase", "delivery", "returns", "support"],
    },
    CanonicalBusinessModel.SUBSCRIPTION: {
        "required_checks": ["recurring_pricing", "renewal_terms", "cancellation_ease", "billing_transparency"],
        "question_categories": ["discovery", "comparison", "specification", "purchase", "delivery", "returns", "support", "post_purchase"],
    },
    CanonicalBusinessModel.B2B_COMMERCE: {
        "required_checks": ["bulk_pricing", "moq_disclosure", "quote_rfq_flow", "account_pricing", "purchase_order_workflow"],
        "question_categories": ["discovery", "comparison", "specification", "compatibility", "purchase", "delivery", "support"],
    },
    CanonicalBusinessModel.DIGITAL_PRODUCTS: {
        "required_checks": ["instant_delivery", "licensing_terms", "download_access_clarity", "digital_refund_policy"],
        "question_categories": ["discovery", "comparison", "specification", "compatibility", "purchase", "returns", "support", "post_purchase"],
    },
}


ClassificationStatus = Literal[
    "classified",
    "user_confirmed",
    "mixed",
    "insufficient_evidence",
]


class BusinessModelSignal(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: CanonicalBusinessModel
    signal_kind: str
    strength: Literal["strong", "moderate"]
    evidence_id: str
    url: Optional[str] = None
    detail: str = ""


class BusinessModelClassification(BaseModel):
    """Canonical business-model classification result shared across all pillars."""

    model_config = ConfigDict(frozen=True)

    primary_model: CanonicalBusinessModel = CanonicalBusinessModel.UNKNOWN_MIXED
    secondary_models: List[CanonicalBusinessModel] = Field(default_factory=list)
    confidence: Optional[float] = None
    status: ClassificationStatus = "insufficient_evidence"
    evidence_ids: List[str] = Field(default_factory=list)
    user_confirmed: bool = False
    signals: List[BusinessModelSignal] = Field(default_factory=list)
    basis: str = ""


_USER_TYPE_ALIASES: Dict[str, CanonicalBusinessModel] = {
    "ecommerce": CanonicalBusinessModel.ECOMMERCE_D2C,
    "e_commerce": CanonicalBusinessModel.ECOMMERCE_D2C,
    "ecommerce_d2c": CanonicalBusinessModel.ECOMMERCE_D2C,
    "d2c": CanonicalBusinessModel.ECOMMERCE_D2C,
    "retail": CanonicalBusinessModel.ECOMMERCE_D2C,
    "online_store": CanonicalBusinessModel.ECOMMERCE_D2C,
    "saas": CanonicalBusinessModel.B2B_SAAS,
    "b2b_saas": CanonicalBusinessModel.B2B_SAAS,
    "software": CanonicalBusinessModel.B2B_SAAS,
    "subscription": CanonicalBusinessModel.SUBSCRIPTION,
    "subscription_business": CanonicalBusinessModel.SUBSCRIPTION,
    "marketplace": CanonicalBusinessModel.MARKETPLACE,
    "b2b_commerce": CanonicalBusinessModel.B2B_COMMERCE,
    "wholesale": CanonicalBusinessModel.B2B_COMMERCE,
    "b2b_ecommerce": CanonicalBusinessModel.B2B_COMMERCE,
    "digital_products": CanonicalBusinessModel.DIGITAL_PRODUCTS,
    "digital_downloads": CanonicalBusinessModel.DIGITAL_PRODUCTS,
    "digital_store": CanonicalBusinessModel.DIGITAL_PRODUCTS,
    "local": CanonicalBusinessModel.LOCAL_BUSINESS,
    "local_business": CanonicalBusinessModel.LOCAL_BUSINESS,
    "local_services": CanonicalBusinessModel.LOCAL_BUSINESS,
    "clinic": CanonicalBusinessModel.LOCAL_BUSINESS,
    "healthcare": CanonicalBusinessModel.LOCAL_BUSINESS,
    "professional_services": CanonicalBusinessModel.PROFESSIONAL_SERVICES,
    "agency": CanonicalBusinessModel.PROFESSIONAL_SERVICES,
    "agency_services": CanonicalBusinessModel.PROFESSIONAL_SERVICES,
    "consulting": CanonicalBusinessModel.PROFESSIONAL_SERVICES,
    "lead_gen": CanonicalBusinessModel.LEAD_GENERATION,
    "lead_generation": CanonicalBusinessModel.LEAD_GENERATION,
    "b2b_lead_gen": CanonicalBusinessModel.LEAD_GENERATION,
    "b2c_lead_gen": CanonicalBusinessModel.LEAD_GENERATION,
    "publisher": CanonicalBusinessModel.PUBLISHER_MEDIA,
    "publisher_media": CanonicalBusinessModel.PUBLISHER_MEDIA,
    "publisher_content": CanonicalBusinessModel.PUBLISHER_MEDIA,
    "media": CanonicalBusinessModel.PUBLISHER_MEDIA,
    "blog": CanonicalBusinessModel.PUBLISHER_MEDIA,
    "education": CanonicalBusinessModel.EDUCATION,
    "education_courses": CanonicalBusinessModel.EDUCATION,
    "courses": CanonicalBusinessModel.EDUCATION,
    "booking": CanonicalBusinessModel.BOOKING_APPOINTMENT,
    "booking_appointment": CanonicalBusinessModel.BOOKING_APPOINTMENT,
    "booking_reservation": CanonicalBusinessModel.BOOKING_APPOINTMENT,
    "appointment": CanonicalBusinessModel.BOOKING_APPOINTMENT,
    "financial": CanonicalBusinessModel.FINANCIAL_SERVICES,
    "financial_services": CanonicalBusinessModel.FINANCIAL_SERVICES,
    "fintech": CanonicalBusinessModel.FINANCIAL_SERVICES,
    "unknown": CanonicalBusinessModel.UNKNOWN_MIXED,
    "mixed": CanonicalBusinessModel.UNKNOWN_MIXED,
    "unknown_mixed": CanonicalBusinessModel.UNKNOWN_MIXED,
}


def normalize_business_model_name(raw: Optional[str]) -> Optional[CanonicalBusinessModel]:
    if not raw:
        return None
    norm = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    if norm in _USER_TYPE_ALIASES:
        return _USER_TYPE_ALIASES[norm]
    for member in CanonicalBusinessModel:
        if member.value.lower() == norm:
            return member
    return None


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _ev_id(url: str, signal_kind: str) -> str:
    digest = hashlib.sha256(f"{url}|{signal_kind}".encode("utf-8")).hexdigest()[:10]
    return f"ev_bm_{signal_kind}_{digest}"


def _extract_schema_types(page: Any) -> List[str]:
    types = [str(s).strip().lower() for s in (_get(page, "schema_types") or []) if s]
    for raw in (_get(page, "raw_schema") or []) + (_get(page, "structured_data") or []):
        if isinstance(raw, dict):
            t = raw.get("@type")
            if isinstance(t, list):
                types.extend(str(x).strip().lower() for x in t if x)
            elif t:
                types.append(str(t).strip().lower())
    return list(dict.fromkeys(types))


def classify_business_model(
    pages: Sequence[Any] = (),
    *,
    user_confirmed_type: Optional[str] = None,
    business_profile: Optional[Any] = None,
    evidence_records: Optional[Sequence[Any]] = None,
) -> BusinessModelClassification:
    """Classify business model from multi-signal structured evidence.

    Never uses a single weak keyword as conclusive evidence and never assigns
    an uncalibrated numerical confidence score (``confidence`` stays ``None``).
    """
    del evidence_records
    signals: List[BusinessModelSignal] = []

    def _add(
        model: CanonicalBusinessModel,
        kind: str,
        strength: Literal["strong", "moderate"],
        url: str,
        detail: str,
    ) -> None:
        eid = _ev_id(url, kind)
        if not any(s.evidence_id == eid and s.model == model for s in signals):
            signals.append(BusinessModelSignal(
                model=model,
                signal_kind=kind,
                strength=strength,
                evidence_id=eid,
                url=url or None,
                detail=detail,
            ))

    article_pages = 0
    for page in (pages or []):
        url = str(_get(page, "url", "") or "").strip()
        path = urlparse(url).path.lower()
        title = str(_get(page, "title", "") or "")
        h1s = [str(h) for h in (_get(page, "h1") or []) if h]
        body = str(_get(page, "body_text", "") or _get(page, "text_content", "") or "")
        raw_html = str(_get(page, "raw_html", "") or _get(page, "rendered_html", "") or "")
        ctas = [str(c) for c in (_get(page, "ctas") or []) + (_get(page, "call_to_actions") or []) if c]
        links = [str(l).lower() for l in (_get(page, "internal_links") or []) if l]
        schemas = _extract_schema_types(page)

        text_blob = f"{title} {' '.join(h1s)} {body[:3000]} {' '.join(ctas)}".lower()
        html_blob = raw_html[:4000].lower()
        combined = f"{text_blob} {html_blob}"

        # --- E-COMMERCE / D2C ---
        if any(s in ("product", "offer", "aggregateoffer", "store", "onlinestore") for s in schemas):
            _add(CanonicalBusinessModel.ECOMMERCE_D2C, "product_schema", "strong", url, "Product/Offer JSON-LD schema observed")
        if re.search(r"/(?:product|products|shop|store|collections|catalog|sku|item)(?:/|$)", path):
            _add(CanonicalBusinessModel.ECOMMERCE_D2C, "product_page_url", "strong", url, f"Product/catalog path: {path}")
        if (
            re.search(r"/(?:cart|checkout|bag|basket)(?:/|$)", path)
            or any(re.search(r"/(?:cart|checkout)(?:/|$)", l) for l in links)
        ):
            _add(CanonicalBusinessModel.ECOMMERCE_D2C, "cart_or_checkout_path", "strong", url, "Cart or checkout route observed")
        if any(p in combined for p in ("add to cart", "add to bag", "shopping cart", "proceed to checkout", "in stock", "free shipping")):
            _add(CanonicalBusinessModel.ECOMMERCE_D2C, "cart_checkout_ui", "strong", url, "Cart/checkout/inventory UI observed")

        # --- SUBSCRIPTION ---
        if any(p in text_blob for p in ("subscribe & save", "subscribe and save", "monthly box", "recurring delivery", "auto-deliver", "cancel anytime", "membership plan")):
            _add(CanonicalBusinessModel.SUBSCRIPTION, "subscription_mechanics", "strong", url, "Recurring subscription/delivery mechanics observed")
        if re.search(r"\b(?:billed\s+(?:monthly|annually)|per\s+month\s+membership|monthly\s+subscription)\b", text_blob):
            _add(CanonicalBusinessModel.SUBSCRIPTION, "recurring_billing", "moderate", url, "Recurring billing terms observed")

        # --- B2B SAAS ---
        if any(s in ("softwareapplication", "webapplication", "saas") for s in schemas):
            _add(CanonicalBusinessModel.B2B_SAAS, "software_schema", "strong", url, "SoftwareApplication JSON-LD schema observed")
        if re.search(r"/(?:pricing|plans)(?:/|$)", path) and any(k in text_blob for k in ("per user", "per seat", "/month", "/mo", "annual billing", "enterprise plan", "free trial")):
            _add(CanonicalBusinessModel.B2B_SAAS, "saas_pricing_plans", "strong", url, "SaaS tiered pricing/plan structure observed")
        if any(re.search(r"/(?:app|dashboard|docs|api|developers)(?:/|$)", l) for l in links) or re.search(r"/(?:app|docs|api|developers)(?:/|$)", path):
            _add(CanonicalBusinessModel.B2B_SAAS, "app_or_api_docs", "moderate", url, "Application or developer docs route observed")
        if any(p in text_blob for p in ("start free trial", "book a demo", "request a demo", "single sign-on", "sso", "rest api", "webhooks")):
            _add(CanonicalBusinessModel.B2B_SAAS, "saas_motion_signals", "moderate", url, "SaaS trial/demo/API signals observed")

        # --- MARKETPLACE ---
        if any(p in text_blob for p in ("become a seller", "verified sellers", "browse listings", "multi-vendor", "buyer protection", "sell on our marketplace", "sold by", "seller rating")):
            _add(CanonicalBusinessModel.MARKETPLACE, "marketplace_two_sided", "strong", url, "Two-sided buyer/seller marketplace signals observed")

        # --- B2B COMMERCE (WHOLESALE / BULK) ---
        if sum(1 for k in ("minimum order quantity", "moq", "bulk pricing", "wholesale pricing", "request a quote", "purchase order", "net 30", "net-30", "trade account", "tiered volume") if k in text_blob) >= 2:
            _add(CanonicalBusinessModel.B2B_COMMERCE, "b2b_commerce_bulk_signals", "strong", url, "B2B commerce bulk/MOQ/wholesale ordering signals observed")

        # --- DIGITAL PRODUCTS ---
        if sum(1 for k in ("instant download", "digital download", "license key", "commercial license", "downloadable", "pdf download", "digital delivery") if k in text_blob) >= 2:
            _add(CanonicalBusinessModel.DIGITAL_PRODUCTS, "digital_product_signals", "strong", url, "Digital product licensing/instant-download signals observed")

        # --- LOCAL BUSINESS ---
        if any(s in ("localbusiness", "medicalclinic", "dentist", "physician", "restaurant", "attorney", "legalservice", "plumber", "autorepair", "hairsalon", "hospital") for s in schemas):
            _add(CanonicalBusinessModel.LOCAL_BUSINESS, "local_business_schema", "strong", url, "LocalBusiness subtype schema observed")
        if any(p in text_blob for p in ("opening hours", "business hours", "get directions", "service area", "visit our clinic", "walk-ins welcome")):
            _add(CanonicalBusinessModel.LOCAL_BUSINESS, "local_location_signals", "strong", url, "Physical hours/directions/service area observed")

        # --- BOOKING / APPOINTMENT ---
        if any(s in ("reservation", "lodgingbusiness", "hotel", "eventreservation") for s in schemas):
            _add(CanonicalBusinessModel.BOOKING_APPOINTMENT, "booking_schema", "strong", url, "Reservation/booking schema observed")
        if any(p in text_blob for p in ("book an appointment", "schedule an appointment", "check availability", "nightly rate", "check-in", "reserve a table", "book your stay")):
            _add(CanonicalBusinessModel.BOOKING_APPOINTMENT, "booking_ui", "strong", url, "Appointment/reservation booking flow observed")

        # --- EDUCATION ---
        if any(s in ("course", "educationalorganization", "collegeoruniversity", "learningresource") for s in schemas):
            _add(CanonicalBusinessModel.EDUCATION, "course_schema", "strong", url, "Course/EducationalOrganization schema observed")
        if any(p in text_blob for p in ("enroll now", "course curriculum", "download syllabus", "tuition", "next cohort", "accredited program", "student portal")):
            _add(CanonicalBusinessModel.EDUCATION, "course_enrollment", "strong", url, "Course enrollment/curriculum structure observed")

        # --- FINANCIAL SERVICES ---
        if any(s in ("financialservice", "bankorcreditunion", "insuranceagency", "loanorcredit") for s in schemas):
            _add(CanonicalBusinessModel.FINANCIAL_SERVICES, "financial_schema", "strong", url, "FinancialService schema observed")
        if sum(1 for k in ("apr", "fdic", "mortgage", "brokerage", "wealth management", "personal loan", "credit score", "fiduciary") if k in text_blob) >= 2:
            _add(CanonicalBusinessModel.FINANCIAL_SERVICES, "financial_product_terms", "strong", url, "Multiple financial service product disclosures observed")

        # --- PUBLISHER / MEDIA ---
        if any(s in ("newsarticle", "article", "blogposting", "reportage") for s in schemas):
            article_pages += 1
        if any(p in text_blob for p in ("subscribe to our newsletter", "editorial guidelines", "masthead", "subscriber-only", "latest issue")):
            _add(CanonicalBusinessModel.PUBLISHER_MEDIA, "editorial_publisher_signals", "moderate", url, "Editorial/publisher signals observed")

        # --- PROFESSIONAL SERVICES & LEAD GENERATION ---
        if any(s in ("professionalservice", "accountingservice", "consulting") for s in schemas):
            _add(CanonicalBusinessModel.PROFESSIONAL_SERVICES, "professional_service_schema", "strong", url, "ProfessionalService schema observed")
        if sum(1 for k in ("case studies", "practice areas", "advisory", "consulting", "our clients", "engagement model") if k in text_blob) >= 2:
            _add(CanonicalBusinessModel.PROFESSIONAL_SERVICES, "professional_services_copy", "moderate", url, "Multiple professional services indicators observed")
        if any(p in text_blob for p in ("request consultation", "request a consultation", "schedule a consultation", "book a consultation")) and (
            any("contact" in l for l in links) or "/contact" in path
        ):
            _add(CanonicalBusinessModel.PROFESSIONAL_SERVICES, "consultative_intake_cta", "moderate", url, "Consultative intake CTA with contact route observed")
        if any(p in text_blob for p in ("request a quote", "get a free quote", "schedule a consultation", "contact sales")):
            _add(CanonicalBusinessModel.LEAD_GENERATION, "lead_gen_cta", "moderate", url, "Lead-generation quote/consultation CTA observed")

    if article_pages >= 2:
        _add(CanonicalBusinessModel.PUBLISHER_MEDIA, "multi_article_schema", "strong", "", f"Article/NewsArticle schema across {article_pages} pages")

    # Actual business descriptions from verified BusinessProfile
    if business_profile is not None:
        ev_status = str(_get(business_profile, "evidence_status", "") or "").lower()
        if ev_status not in ("", "insufficient_evidence"):
            bp_model = normalize_business_model_name(str(_get(business_profile, "business_model", "") or ""))
            if bp_model and bp_model != CanonicalBusinessModel.UNKNOWN_MIXED:
                _add(bp_model, "verified_business_profile", "strong", "", f"Verified BusinessProfile model: {bp_model.value}")

    all_ev_ids = list(dict.fromkeys(s.evidence_id for s in signals))

    # User-confirmed business type always sets primary_model and user_confirmed=True
    if user_confirmed_type:
        confirmed_model = normalize_business_model_name(user_confirmed_type)
        if confirmed_model is not None:
            secondary = _rank_secondary_models(signals, exclude=confirmed_model)
            return BusinessModelClassification(
                primary_model=confirmed_model,
                secondary_models=secondary,
                confidence=None,
                status="user_confirmed",
                evidence_ids=all_ev_ids,
                user_confirmed=True,
                signals=signals,
                basis=f"User-confirmed business model: {confirmed_model.value}.",
            )

    # Aggregate evidence by model: require >= 1 strong signal OR >= 2 independent moderate signals
    model_scores: Dict[CanonicalBusinessModel, Tuple[int, int]] = {}  # model -> (strong_count, moderate_count)
    for sig in signals:
        st, mod = model_scores.get(sig.model, (0, 0))
        if sig.strength == "strong":
            model_scores[sig.model] = (st + 1, mod)
        else:
            model_scores[sig.model] = (st, mod + 1)

    qualified: List[Tuple[CanonicalBusinessModel, int, int]] = [
        (m, st, mod)
        for m, (st, mod) in model_scores.items()
        if st >= 1 or mod >= 2
    ]

    if not qualified:
        return BusinessModelClassification(
            primary_model=CanonicalBusinessModel.UNKNOWN_MIXED,
            secondary_models=[],
            confidence=None,
            status="insufficient_evidence",
            evidence_ids=all_ev_ids,
            user_confirmed=False,
            signals=signals,
            basis="Insufficient corroborating evidence to classify business model without relying on weak single keywords.",
        )

    # Sort deterministically by (strong_count * 3 + moderate_count, strong_count)
    qualified.sort(key=lambda item: (item[1] * 3 + item[2], item[1]), reverse=True)
    primary = qualified[0][0]
    secondary = [m for m, st, mod in qualified[1:] if st >= 1 or mod >= 2]
    status: ClassificationStatus = "classified"
    if len(qualified) >= 2 and (qualified[0][1] * 3 + qualified[0][2]) == (qualified[1][1] * 3 + qualified[1][2]):
        # Tie between strong models -> still pick deterministic primary and list secondary, note mixed
        status = "mixed"

    primary_ev_ids = [s.evidence_id for s in signals if s.model == primary or s.model in secondary]
    return BusinessModelClassification(
        primary_model=primary,
        secondary_models=secondary,
        confidence=None,
        status=status,
        evidence_ids=list(dict.fromkeys(primary_ev_ids)),
        user_confirmed=False,
        signals=signals,
        basis=(
            f"Classified as {primary.value} from {len(primary_ev_ids)} corroborated evidence signal(s)"
            + (f" with secondary model(s): {', '.join(m.value for m in secondary)}." if secondary else ".")
        ),
    )


def _rank_secondary_models(
    signals: Sequence[BusinessModelSignal],
    *,
    exclude: CanonicalBusinessModel,
) -> List[CanonicalBusinessModel]:
    counts: Dict[CanonicalBusinessModel, Tuple[int, int]] = {}
    for sig in signals:
        if sig.model == exclude:
            continue
        st, mod = counts.get(sig.model, (0, 0))
        counts[sig.model] = (st + 1, mod) if sig.strength == "strong" else (st, mod + 1)
    qualified = [(m, st, mod) for m, (st, mod) in counts.items() if st >= 1 or mod >= 2]
    qualified.sort(key=lambda item: (item[1] * 3 + item[2], item[1]), reverse=True)
    return [m for m, _, _ in qualified]


def to_cro_business_model(model: CanonicalBusinessModel) -> Any:
    """Map CanonicalBusinessModel -> CROBusinessModelType."""
    from app.cro.models import CROBusinessModelType

    mapping = {
        CanonicalBusinessModel.ECOMMERCE_D2C: CROBusinessModelType.ECOMMERCE,
        CanonicalBusinessModel.B2B_SAAS: CROBusinessModelType.SAAS,
        CanonicalBusinessModel.SUBSCRIPTION: CROBusinessModelType.SUBSCRIPTION,
        CanonicalBusinessModel.MARKETPLACE: CROBusinessModelType.MARKETPLACE,
        CanonicalBusinessModel.B2B_COMMERCE: CROBusinessModelType.ECOMMERCE,
        CanonicalBusinessModel.DIGITAL_PRODUCTS: CROBusinessModelType.ECOMMERCE,
        CanonicalBusinessModel.LOCAL_BUSINESS: CROBusinessModelType.LOCAL_SERVICES,
        CanonicalBusinessModel.PROFESSIONAL_SERVICES: CROBusinessModelType.PROFESSIONAL_SERVICES,
        CanonicalBusinessModel.LEAD_GENERATION: CROBusinessModelType.B2B_LEAD_GEN,
        CanonicalBusinessModel.PUBLISHER_MEDIA: CROBusinessModelType.PUBLISHER_CONTENT,
        CanonicalBusinessModel.EDUCATION: CROBusinessModelType.EDUCATION_COURSES,
        CanonicalBusinessModel.BOOKING_APPOINTMENT: CROBusinessModelType.BOOKING_RESERVATION,
        CanonicalBusinessModel.FINANCIAL_SERVICES: CROBusinessModelType.FINANCIAL_SERVICES,
        CanonicalBusinessModel.UNKNOWN_MIXED: CROBusinessModelType.UNKNOWN,
    }
    return mapping.get(model, CROBusinessModelType.UNKNOWN)
