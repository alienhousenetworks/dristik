"""Wave 3: deterministic evidence and contradiction validator (no LLM).

Checks, in the order of the specification (Part 7):
 1. Schema validation of every agent result (structure + enums).
 2. Evidence existence: unknown evidence IDs are stripped and flagged HALLUCINATED_EVIDENCE_ID.
 3. Content grounding: the supporting_quote must be in the cited evidence, and the claimed value
    must be in (or directly entailed by) the quote. Numbers and years must appear in the quote;
    names in the quote or evidence; descriptive values need high content-word coverage.
 4. Status: VERIFIED | PENDING_VERIFICATION | INSUFFICIENT_EVIDENCE | CONFLICTED.
 5. Referential integrity and candidate -> final ID mapping (prices, segments, dependencies).
 6. Entity resolution (duplicate offerings and segments).
 7. Cross-agent contradictions (hybrid customer model, free vs paid, missing tier, geography vs
    currency, orphan segments, Agent 0 thesis deltas).
 8. Freshness (evidence age, stale copyright years).
 9. Coverage per required dimension, with the partial-crawl cap.
10. Classification sanity and per-agent rule checks (legal name, founding year, countries,
    feature-named offerings, confirmed segments, price grounding, comparable range groups).
11. Routing quality metrics.
The validator never edits agent outputs; corrections are written to ``corrected_outputs``.
"""
from __future__ import annotations

import copy
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.orchestration.business_intelligence.contracts import (
    NOT_APPLICABLE,
    UNKNOWN,
    ClaimContract,
    ClaimType,
    ConflictRecord,
    CoverageMetrics,
    EntityRegistry,
    EvidenceItem,
    IdMapping,
    PageIndexEntry,
    QualityMetrics,
    SharedOutputEnvelope,
    ValidatorReport,
    VerificationStatus,
)
from app.orchestration.business_intelligence.geo_data import (
    CURRENCY_COUNTRIES,
    country_code,
    currency_code,
    is_region,
)
from app.orchestration.business_intelligence.schemas import (
    AGENT_0,
    AGENT_1,
    AGENT_2,
    AGENT_3,
    AGENT_4,
    PERSONA_ROLES,
    REQUIRED_DIMENSIONS,
    SINGLE_VALUED_DIMENSIONS,
    as_list,
    dimension_values,
    iter_list,
    norm_enum,
    validate_result,
)

CORPORATE_SUFFIX = re.compile(
    r"\b(?:inc|incorporated|llc|l\.l\.c|ltd|limited|gmbh|corp|corporation|co|company|plc|llp|lp|sa|s\.a|sas|"
    r"sarl|srl|s\.r\.l|bv|b\.v|nv|n\.v|ag|ab|as|a/s|oy|kk|pty|pvt|private limited|spa|s\.p\.a|kg|ohg|ug)\.?$",
    re.I,
)
FEATURE_WORDS = {
    "dark mode", "csv export", "export", "import", "dashboard", "dashboards", "analytics", "reporting", "reports",
    "notifications", "alerts", "search", "filters", "sso", "single sign-on", "2fa", "two-factor authentication",
    "api access", "integrations", "templates", "automation", "workflows", "audit log", "audit logs", "permissions",
    "roles", "user management", "mobile app", "offline mode", "real-time sync", "sync", "backup", "backups",
    "custom fields", "tags", "comments", "calendar view", "kanban", "kanban board", "drag and drop", "white label",
}
# Confirmation needs case studies, named testimonials or customer logos with context.
# "Trusted by 400+ customers" is a company claim, not confirmation.
SOCIAL_PROOF_RE = re.compile(
    r"\b(?:case\s+stud(?:y|ies)|testimonials?|customer\s+stor(?:y|ies)|success\s+stor(?:y|ies)|customer\s+logos?)\b"
    r"|[\"“][^\"”]{10,}[\"”]\s*[-—–]\s*[A-Z][\w.'-]+",
    re.I,
)
LEGAL_PAGE_RE = re.compile(r"/(?:terms|privacy|legal|imprint|impressum|tos|cookie|disclaimer)", re.I)
_YEAR_RE = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_STOP = {"the", "and", "for", "with", "our", "your", "you", "are", "that", "this", "from", "into", "their", "its",
         "has", "have", "was", "were", "will", "can", "all", "any", "not", "but", "they", "them", "who", "what",
         "of", "to", "in", "on", "a", "an", "is", "by", "as", "or", "be", "at", "it", "we", "us"}
DESCRIPTIVE_THRESHOLD = 0.75


# ------------------------------------------------------------------ text helpers
def _norm(text: str) -> str:
    t = str(text or "").lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    t = re.sub(r"[^\w$€£¥₹%.\-/']+", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _num(token: str) -> str:
    raw = token.replace(",", "")
    try:
        val = float(raw)
    except ValueError:
        return raw
    return str(int(val)) if val == int(val) else f"{val:.2f}".rstrip("0").rstrip(".")


def _numbers(text: str) -> Set[str]:
    return {_num(m) for m in _NUM_RE.findall(str(text or ""))}


def _content_words(text: str) -> Set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", _norm(text)) if len(w) > 2 and w not in _STOP}


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(_stringify(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        for key in ("value", "name", "amount", "text"):
            if key in value and not isinstance(value[key], (dict, list)):
                return _stringify(value[key])
        return "; ".join(_stringify(v) for v in value.values() if isinstance(v, (str, int, float)))
    return str(value).strip()


def quote_in_evidence(quote: str, evidence_text: str) -> bool:
    q, ev = _norm(quote), _norm(evidence_text)
    return bool(q) and q in ev


def ground_value(value: Any, quote: str, evidence_text: str) -> Tuple[bool, str]:
    """Is the claimed value in, or directly entailed by, the quote (and cited evidence)?"""
    val = _stringify(value)
    if not val or val in (UNKNOWN, NOT_APPLICABLE):
        return False, "observed claim has no value"
    v_norm, q_norm, ev_norm = _norm(val), _norm(quote), _norm(evidence_text)
    nums = _numbers(val)
    if nums:
        missing = nums - _numbers(quote)
        if missing:
            return False, f"number(s) {sorted(missing)} not in the supporting quote"
        for sym in ("$", "€", "£", "¥", "₹"):
            if sym in val and sym not in quote:
                return False, f"currency '{sym}' not in the supporting quote"
        return True, "numbers match the quote"
    if v_norm and (v_norm in q_norm or (len(v_norm.split()) <= 8 and v_norm in ev_norm)):
        return True, "value found in quote/evidence"
    words = _content_words(val)
    if not words:
        return False, "value has no checkable content"
    coverage = len(words & (_content_words(quote) | _content_words(evidence_text))) / len(words)
    if coverage >= DESCRIPTIVE_THRESHOLD:
        return True, f"descriptive match ({coverage:.0%} of content words)"
    return False, f"descriptive claim weakly grounded ({coverage:.0%} of content words)"


# ------------------------------------------------------------------ the validator
class DeterministicValidator:
    """Wave 3 deterministic validator over Agent 0-4 outputs and the evidence store."""

    def __init__(self, *, max_evidence_age_days: int = 365, partial_crawl_threshold: float = 0.8,
                 stale_copyright_years: int = 2):
        self.max_evidence_age_days = max_evidence_age_days
        self.partial_crawl_threshold = partial_crawl_threshold
        self.stale_copyright_years = stale_copyright_years

    # The public entry point.
    def validate(
        self,
        *,
        outputs: Dict[str, SharedOutputEnvelope],
        evidence_store: Sequence[EvidenceItem],
        crawl_completeness: float = 1.0,
        page_index: Optional[Sequence[PageIndexEntry]] = None,
        entity_registry: Optional[EntityRegistry] = None,
        routes: Optional[Dict[str, Dict[str, Any]]] = None,
        agent0_thesis: Optional[Dict[str, Any]] = None,
    ) -> ValidatorReport:
        ctx = _Ctx(self, outputs, evidence_store, crawl_completeness, page_index or [], entity_registry, routes or {})
        ctx.schema_checks()
        ctx.id_mappings_from_agent2()
        ctx.claims()
        ctx.agent1_rules()  # before conflict detection: unsupported claims must not create conflicts
        ctx.single_value_conflicts()
        ctx.agent2_rules()
        ctx.agent3_rules()
        ctx.agent4_rules()
        ctx.cross_agent(agent0_thesis or {})
        ctx.entity_resolution()
        ctx.coverage()
        return ctx.report()


class _Ctx:
    def __init__(self, v: DeterministicValidator, outputs: Dict[str, SharedOutputEnvelope],
                 evidence_store: Sequence[EvidenceItem], crawl_completeness: float,
                 page_index: Sequence[PageIndexEntry], registry: Optional[EntityRegistry],
                 routes: Dict[str, Dict[str, Any]]):
        self.v = v
        self.outputs = outputs
        self.ev_map: Dict[str, EvidenceItem] = {e.evidence_id: e for e in evidence_store}
        self.evidence_store = evidence_store
        self.crawl_completeness = crawl_completeness
        self.pages: Dict[str, PageIndexEntry] = {p.page_id: p for p in page_index}
        self.registry = registry
        self.routes = routes
        self.results: Dict[str, Dict[str, Any]] = {
            aid: copy.deepcopy(env.result) if isinstance(env.result, dict) else {} for aid, env in outputs.items()
        }
        self.verified: List[ClaimContract] = []
        self.pending: List[ClaimContract] = []
        self.rejected: List[Dict[str, Any]] = []
        self.conflicts: List[ConflictRecord] = []
        self.id_mappings: List[IdMapping] = []
        self.cand_to_final: Dict[str, str] = {}
        self.final_offering_ids: Set[str] = set()
        self.thesis_deltas: List[Dict[str, Any]] = []
        self.schema_report: Dict[str, List[str]] = {}
        self.violations: List[Dict[str, Any]] = []
        self.duplicates: List[Dict[str, Any]] = []
        self.unresolved_links: List[Dict[str, Any]] = []
        self.coverage_summary: Dict[str, CoverageMetrics] = {}
        self.quality: Dict[str, QualityMetrics] = {}
        self.dimension_status: Dict[str, Dict[str, str]] = {}
        self.claims_by_agent: Dict[str, List[ClaimContract]] = defaultdict(list)
        self.grounding_notes: Dict[str, str] = {}

    # ---------------------------------------------------------- helpers
    def res(self, agent_id: str) -> Dict[str, Any]:
        return self.results.get(agent_id) or {}

    def violation(self, agent_id: str, rule: str, detail: str, *, record_id: str = "", action: str = "flagged") -> None:
        self.violations.append({"agent_id": agent_id, "rule": rule, "record_id": record_id, "detail": detail,
                                "action": action})

    def conflict(self, ctype: str, parties: List[str], description: str, *, hint: str = "",
                 evidence_ids: Optional[List[str]] = None, status: str = "open", severity: str = "major",
                 claim_ids: Optional[List[str]] = None, cid: Optional[str] = None) -> ConflictRecord:
        rec = ConflictRecord(
            conflict_id=cid or f"conf_{ctype}_{len(self.conflicts) + 1:03d}", conflict_type=ctype, parties=parties,
            evidence_ids=list(evidence_ids or []), description=description, resolution_hint=hint,
            status=status,  # type: ignore[arg-type]
            severity=severity,  # type: ignore[arg-type]
            claim_ids=list(claim_ids or []),
        )
        self.conflicts.append(rec)
        return rec

    def ev_text(self, ids: Iterable[str]) -> str:
        return "\n".join(self.ev_map[e].content for e in ids if e in self.ev_map)

    def valid_ids(self, ids: Iterable[str]) -> List[str]:
        return [e for e in (ids or []) if e in self.ev_map]

    def resolve(self, oid: str) -> str:
        return self.cand_to_final.get(oid, oid)

    # ---------------------------------------------------------- 1. schema
    def schema_checks(self) -> None:
        for aid, env in self.outputs.items():
            errors = validate_result(aid, self.res(aid)) if env.status != "failed" else ["agent failed"]
            errors += [w.removeprefix("schema: ") for w in env.warnings if w.startswith("schema: ")]
            if errors:
                self.schema_report[aid] = errors

    # ---------------------------------------------------------- 5a. ID mapping
    def id_mappings_from_agent2(self) -> None:
        a2 = self.res(AGENT_2)
        for row in iter_list(a2, "candidate_resolution"):
            cand, final = str(row.get("candidate_id") or ""), str(row.get("final_id") or "")
            decision = str(row.get("decision") or "CONFIRM").upper()
            if decision not in ("CONFIRM", "SPLIT", "MERGE", "RENAME", "REJECT"):
                decision = "CONFIRM"
            if not cand or (not final and decision != "REJECT"):
                continue
            self.id_mappings.append(IdMapping(candidate_id=cand, final_id=final or "rejected",
                                              decision=decision,  # type: ignore[arg-type]
                                              reason=str(row.get("reason") or "")))
            if final and decision != "REJECT":
                self.cand_to_final.setdefault(cand, final)
        for off in iter_list(a2, "offerings"):
            if off.get("offering_id"):
                oid = str(off["offering_id"])
                self.final_offering_ids.add(oid)
                for cand in as_list(off.get("mapped_candidate_ids")):
                    self.cand_to_final.setdefault(str(cand), oid)

    # ---------------------------------------------------------- 2-4. claims
    def claims(self) -> None:
        for aid, env in self.outputs.items():
            for claim in env.claims:
                c = claim.model_copy(deep=True)
                c.entity_id = self.resolve(c.entity_id)
                if c.claim_type == ClaimType.HYPOTHESIS and aid != "business.semantic_strategist.v3":
                    self.rejected.append({"claim_id": c.claim_id, "agent_id": aid, "reason": "HYPOTHESIS_NOT_ALLOWED",
                                          "detail": "Only Agent 5 may emit hypotheses."})
                    continue
                missing = [e for e in c.evidence_ids if e not in self.ev_map]
                if missing:
                    self.rejected.append({"claim_id": c.claim_id, "agent_id": aid, "reason": "HALLUCINATED_EVIDENCE_ID",
                                          "missing_evidence_ids": missing})
                    c.evidence_ids = self.valid_ids(c.evidence_ids)
                c.source_urls = list(dict.fromkeys(c.source_urls + [self.ev_map[e].url for e in c.evidence_ids]))
                if not c.evidence_ids:
                    c.verification_status = VerificationStatus.INSUFFICIENT_EVIDENCE
                    self.grounding_notes[c.claim_id] = "no valid evidence"
                    self.pending.append(c)
                    self.claims_by_agent[aid].append(c)
                    continue
                text = self.ev_text(c.evidence_ids)
                if c.claim_type == ClaimType.OBSERVED:
                    if not c.supporting_quote.strip():
                        ok, why = False, "observed claim without supporting_quote"
                    elif not quote_in_evidence(c.supporting_quote, text):
                        ok, why = False, "supporting_quote not found in the cited evidence"
                    else:
                        ok, why = ground_value(c.value, c.supporting_quote, text)
                else:
                    ok = False
                    why = ("inferred claim awaiting Agent 5" if c.reasoning_summary.strip()
                           else "inferred claim without a stated inference step")
                c.verification_status = VerificationStatus.VERIFIED if ok else VerificationStatus.PENDING_VERIFICATION
                self.grounding_notes[c.claim_id] = why
                (self.verified if ok else self.pending).append(c)
                self.claims_by_agent[aid].append(c)

    def _downgrade(self, claim: ClaimContract, reason: str) -> None:
        if claim.verification_status == VerificationStatus.VERIFIED:
            claim.verification_status = VerificationStatus.PENDING_VERIFICATION
            self.verified = [c for c in self.verified if c is not claim]
            self.pending.append(claim)
        self.grounding_notes[claim.claim_id] = reason

    def single_value_conflicts(self) -> None:
        groups: Dict[Tuple[str, str], List[ClaimContract]] = defaultdict(list)
        for claims in self.claims_by_agent.values():
            for c in claims:
                if c.dimension in SINGLE_VALUED_DIMENSIONS and c.verification_status == VerificationStatus.VERIFIED:
                    key = ("company" if c.entity_type.value == "company" else c.entity_id, c.dimension)
                    groups[key].append(c)
        for (entity, dim), claims in groups.items():
            values = {_norm(_stringify(c.value)) for c in claims}
            if len(values) < 2:
                continue
            for c in claims:
                c.verification_status = VerificationStatus.CONFLICTED
                self.verified = [x for x in self.verified if x is not c]
                self.pending.append(c)
            self.conflict("claim_value_conflict", sorted({c.agent_id for c in claims}),
                          f"Grounded claims disagree on {dim} for {entity}: {sorted(values)}.",
                          hint="Agent 5 must read both sources and decide by directness, attributability and recency.",
                          evidence_ids=[e for c in claims for e in c.evidence_ids],
                          claim_ids=[c.claim_id for c in claims])

    # ---------------------------------------------------------- 10. per-agent rules
    def agent1_rules(self) -> None:
        if AGENT_1 not in self.outputs:
            return
        for c in self.claims_by_agent.get(AGENT_1, []):
            text = self.ev_text(c.evidence_ids)
            if c.dimension == "legal_name":
                name = _stringify(c.value)
                legal_source = any(
                    "legal_entity" in (self.pages.get(self.ev_map[e].page_id).detected_signals.get("identity", [])
                                       if self.pages.get(self.ev_map[e].page_id) else [])
                    or LEGAL_PAGE_RE.search(self.ev_map[e].url) for e in c.evidence_ids
                ) or "©" in c.supporting_quote or "copyright" in c.supporting_quote.lower()
                if not CORPORATE_SUFFIX.search(name.strip().rstrip(".")) and not legal_source:
                    self.violation(AGENT_1, "legal_name_unsupported",
                                   f"'{name}' has no corporate suffix and is not from a footer/legal block",
                                   record_id=c.claim_id, action="claim downgraded to PENDING")
                    self._downgrade(c, "legal name not from a legal block and without corporate suffix")
            if c.dimension in ("founding_history", "founding_year"):
                years = set(_YEAR_RE.findall(_stringify(c.value)))
                if years and not years <= set(_YEAR_RE.findall(text)):
                    self.violation(AGENT_1, "founding_year_not_in_evidence", f"year(s) {sorted(years)} not in cited text",
                                   record_id=c.claim_id, action="claim downgraded to PENDING")
                    self._downgrade(c, "founding year not found in cited text")
        for country in self.agent1_countries(raw=True):
            if not country_code(country) and not is_region(country):
                self.violation(AGENT_1, "unknown_country", f"'{country}' is not a recognised country or region")
        for c in self.claims_by_agent.get(AGENT_1, []):
            if c.dimension == "countries" and c.evidence_ids:
                quote = c.supporting_quote.lower()
                if quote and all(re.fullmatch(r"[\w.-]+\.[a-z]{2,}", tok) for tok in quote.split()):
                    self.violation(AGENT_1, "country_from_tld", "country claim rests on a domain name only",
                                   record_id=c.claim_id, action="claim downgraded to PENDING")
                    self._downgrade(c, "country inferred from TLD only")

    def agent1_countries(self, raw: bool = False) -> List[str]:
        a1 = self.res(AGENT_1)
        vals: List[Any] = []
        foot = a1.get("footprint_and_channels") if isinstance(a1.get("footprint_and_channels"), dict) else {}
        vals += as_list(foot.get("countries"))
        vals += as_list(dimension_values(a1).get("countries"))
        names = [_stringify(v) for v in vals if _stringify(v)]
        if raw:
            return list(dict.fromkeys(names))
        return list(dict.fromkeys(filter(None, (country_code(n) for n in names))))

    def agent2_rules(self) -> None:
        a2 = self.res(AGENT_2)
        if AGENT_2 not in self.outputs:
            return
        offerings = list(iter_list(a2, "offerings"))
        ids = {str(o.get("offering_id")) for o in offerings if o.get("offering_id")}
        candidate_ids = {c.candidate_id for c in (self.registry.offering_candidates if self.registry else [])}
        resolved = {m.candidate_id for m in self.id_mappings}
        for cand in sorted(candidate_ids - resolved):
            mapped = any(cand in as_list(o.get("mapped_candidate_ids")) for o in offerings)
            if not mapped:
                self.violation(AGENT_2, "candidate_not_resolved", f"Agent 0 candidate {cand} has no candidate_resolution",
                               record_id=cand)
        for off in offerings:
            oid = str(off.get("offering_id") or "")
            name = _stringify(off.get("name"))
            evs = self.valid_ids(as_list(off.get("evidence_ids")))
            pages = [p for p in as_list(off.get("source_page_ids")) if not self.pages or p in self.pages]
            if not evs or not pages:
                self.violation(AGENT_2, "offering_without_evidence",
                               f"offering '{name}' needs >=1 valid evidence_id and >=1 source page", record_id=oid)
            if name.strip().lower() in FEATURE_WORDS:
                self.violation(AGENT_2, "feature_named_as_offering", f"'{name}' is a feature, not an offering",
                               record_id=oid)
            mapped = as_list(off.get("mapped_candidate_ids"))
            if candidate_ids and not mapped and not off.get("newly_discovered"):
                self.violation(AGENT_2, "offering_not_mapped",
                               f"offering '{name}' maps to no candidate and is not marked newly_discovered", record_id=oid)
            for dep in as_list(off.get("dependencies")):
                dep_id = self.resolve(str(dep.get("offering_id") if isinstance(dep, dict) else dep))
                if dep_id.startswith(("off_", "off-")) and dep_id not in ids:
                    self.violation(AGENT_2, "dangling_dependency", f"'{name}' depends on unknown offering {dep_id}",
                                   record_id=oid)

    def agent3_rules(self) -> None:
        a3 = self.res(AGENT_3)
        if AGENT_3 not in self.outputs:
            return
        for icp in iter_list(a3, "icps"):
            if not self.valid_ids(as_list(icp.get("evidence_ids"))):
                self.violation(AGENT_3, "icp_without_evidence", "ICP has no valid evidence ID",
                               record_id=str(icp.get("icp_id") or ""))
            for member in as_list(icp.get("buying_committee")):
                role = norm_enum(member.get("role") if isinstance(member, dict) else member)
                if role and role not in PERSONA_ROLES:
                    self.violation(AGENT_3, "unknown_buyer_role", f"role '{role}' not in enum",
                                   record_id=str(icp.get("icp_id") or ""))
        for seg in iter_list(a3, "customer_segments"):
            sid = str(seg.get("segment_id") or seg.get("name") or "")
            types = {norm_enum(t) for t in as_list(seg.get("segment_type"))}
            if {"b2b", "b2c"} <= types:
                self.violation(AGENT_3, "b2b_b2c_merged", f"segment '{sid}' merges B2B and B2C audiences", record_id=sid)
            evs = self.valid_ids(as_list(seg.get("evidence_ids")))
            if norm_enum(seg.get("customer_status")) == "confirmed":
                proof = any(SOCIAL_PROOF_RE.search(self.ev_map[e].content) for e in evs)
                if not proof:
                    self.violation(AGENT_3, "confirmed_without_proof",
                                   f"segment '{sid}' is 'confirmed' without case study/testimonial/logo evidence",
                                   record_id=sid, action="validated_status set to not_confirmed")
                    seg["validated_status"] = "not_confirmed"
            text = self.ev_text(evs)
            for field in ("size", "revenue_band", "evidence_count_claimed", "customer_count"):
                nums = _numbers(_stringify(seg.get(field))) if field != "evidence_count_claimed" else set()
                if nums and not nums <= _numbers(text):
                    self.violation(AGENT_3, "numeric_statistic_not_in_evidence",
                                   f"segment '{sid}' {field}={seg.get(field)!r} not in cited text", record_id=sid)
        for p in iter_list(a3, "buyer_personas"):
            role = norm_enum(p.get("role"))
            if role and role not in PERSONA_ROLES:
                self.violation(AGENT_3, "unknown_buyer_role", f"persona role '{role}' not in enum")
            if not self.valid_ids(as_list(p.get("evidence_ids"))):
                self.violation(AGENT_3, "persona_without_evidence", f"persona '{p.get('title') or role}' has no evidence")

    def agent4_rules(self) -> None:
        a4 = self.res(AGENT_4)
        if AGENT_4 not in self.outputs:
            return
        records = list(iter_list(a4, "pricing_records"))
        by_id = {str(r.get("pricing_id")): r for r in records if r.get("pricing_id")}
        currencies: Set[str] = set()
        for rec in records:
            pid = str(rec.get("pricing_id") or "unknown")
            link = str(rec.get("offering_link") or "")
            resolved = self.resolve(link)
            rec["resolved_offering_id"] = resolved
            if link in ("", "unresolved"):
                self.unresolved_links.append({"pricing_id": pid, "package_name": rec.get("package_name"),
                                              "reason": rec.get("unresolved_reason") or "no offering link"})
            elif resolved != "company-level" and self.final_offering_ids and resolved not in self.final_offering_ids:
                self.unresolved_links.append({"pricing_id": pid, "package_name": rec.get("package_name"),
                                              "reason": f"links to unknown offering '{link}'"})
                self.conflict("unresolved_offering_link", [AGENT_4, AGENT_2],
                              f"Pricing record '{rec.get('package_name')}' links to unknown offering '{link}'.",
                              hint="Verify offering ID mapping in Agent 5.", evidence_ids=as_list(rec.get("evidence_ids")),
                              cid=f"conf_price_link_{pid}")
            amount = rec.get("amount")
            if rec.get("price_visibility") == "custom_quote_only" and amount not in (None, "", UNKNOWN):
                self.conflict("custom_quote_has_numeric_amount", [AGENT_4],
                              "custom_quote_only pricing record must have amount=None.",
                              hint="Amount stripped by the validator.", evidence_ids=as_list(rec.get("evidence_ids")),
                              cid=f"conf_custom_price_{pid}")
                self.violation(AGENT_4, "custom_quote_with_amount", f"'{rec.get('package_name')}' had amount {amount}",
                               record_id=pid, action="amount set to null")
                rec["amount"] = None
                amount = None
            evs = self.valid_ids(as_list(rec.get("evidence_ids")))
            text = self.ev_text(evs)
            if amount not in (None, "", UNKNOWN):
                if _num(str(amount)) not in _numbers(text):
                    self.violation(AGENT_4, "price_not_in_evidence",
                                   f"amount {amount} for '{rec.get('package_name')}' is not in the cited evidence",
                                   record_id=pid, action="record marked unverified")
                    rec["price_verified"] = False
                else:
                    rec["price_verified"] = True
                cur = currency_code(str(rec.get("currency") or ""))
                if cur:
                    currencies.add(cur)
            if not str(rec.get("original_text") or rec.get("supporting_quote") or "").strip():
                self.violation(AGENT_4, "price_without_original_text", "pricing record lacks original_text/supporting_quote",
                               record_id=pid)
            for field, allowed_name in (("billing_unit", "billing unit"), ("billing_frequency", "billing frequency")):
                if rec.get(field) in (None, "") and amount not in (None, ""):
                    self.violation(AGENT_4, f"missing_{field}", f"priced record has no {allowed_name}", record_id=pid)
            toggle_pages = [self.ev_map[e].page_id for e in evs
                            if self.ev_map[e].page_id in self.pages
                            and "price_toggle_detected" in self.pages[self.ev_map[e].page_id].hidden_content_flags]
            if toggle_pages and rec.get("toggle_state_known") is not False and norm_enum(rec.get("billing_frequency")) in ("", "unknown"):
                self.violation(AGENT_4, "price_toggle_state_unknown",
                               "price comes from a page with a monthly/annual toggle but the state is not stated",
                               record_id=pid, action="toggle_state_known set to false")
                rec["toggle_state_known"] = False
        if len(currencies) <= 1 and records and a4.get("regional_pricing_unknown") is not True:
            a4["regional_pricing_unknown"] = True
            self.violation(AGENT_4, "regional_pricing_unknown", "only one currency/region observed",
                           action="regional_pricing_unknown set to true")
        for grp in iter_list(a4, "price_range_summaries"):
            members = [by_id[str(i)] for i in as_list(grp.get("pricing_ids")) if str(i) in by_id]
            keys = {(str(m.get("currency") or "").upper(), norm_enum(m.get("billing_unit")),
                     norm_enum(m.get("billing_frequency"))) for m in members}
            if len(keys) > 1:
                self.violation(AGENT_4, "range_mixes_incomparable_records",
                               f"range group mixes {sorted(keys)}", action="group flagged not comparable")
                grp["comparable"] = False
            amounts = {_num(str(m.get("amount"))) for m in members if m.get("amount") not in (None, "")}
            for bound in ("entry", "mid", "premium", "enterprise", "minimum", "maximum"):
                val = grp.get(bound)
                if val not in (None, "", UNKNOWN, NOT_APPLICABLE) and _numbers(str(val)) and not _numbers(str(val)) <= amounts:
                    self.violation(AGENT_4, "range_value_not_a_published_price",
                                   f"{bound}={val} is not one of the group's published amounts (no averages)")
        fin = a4.get("financial_indicators") if isinstance(a4.get("financial_indicators"), dict) else {}
        all_text = self.ev_text(self.ev_map)
        for key, val in fin.items():
            if val not in (None, "", UNKNOWN, NOT_APPLICABLE) and _numbers(_stringify(val)) and not _numbers(_stringify(val)) <= _numbers(all_text):
                self.violation(AGENT_4, "unpublished_financial_figure", f"{key}={val!r} not in any crawled evidence",
                               action=f"{key} set to UNKNOWN")
                fin[key] = UNKNOWN

    # ---------------------------------------------------------- 7. cross-agent
    def cross_agent(self, thesis: Dict[str, Any]) -> None:
        a1, a2, a3, a4 = self.res(AGENT_1), self.res(AGENT_2), self.res(AGENT_3), self.res(AGENT_4)
        segs = list(iter_list(a3, "customer_segments"))
        a1_model = ""
        if AGENT_1 in self.outputs:
            cls = a1.get("classification") if isinstance(a1.get("classification"), dict) else {}
            a1_model = norm_enum(cls.get("customer_classification") or cls.get("primary_customer_model")
                                 or dimension_values(a1).get("customer_classification") or "")
        seg_types = {norm_enum(t) for s in segs for t in as_list(s.get("segment_type"))}

        # Hybrid check (7.2)
        if a1_model and seg_types and AGENT_3 in self.outputs:
            if a1_model in ("b2b", "b2c") and {"b2b", "b2c"} <= seg_types:
                served = {side: {self.resolve(str(o)) for s in segs if side in {norm_enum(t) for t in as_list(s.get("segment_type"))}
                                 for o in as_list(s.get("served_offering_candidate_ids") or s.get("served_offering_ids"))}
                          for side in ("b2b", "b2c")}
                supported = bool(served["b2b"]) and bool(served["b2c"])
                self.conflict(
                    "customer_model_hybrid_check", [AGENT_1, AGENT_3],
                    f"Agent 1 classified '{a1_model.upper()}', while Agent 3 found both B2B and B2C segments.",
                    hint=("Distinct offerings serve each side: hybrid is supported; confirm primary/secondary by evidence weight."
                          if supported else "No distinct offerings per side: arbitrate in Agent 5."),
                    status="compatible_needs_confirmation" if supported else "open",
                    cid="conf_hybrid_customer_model")
            elif a1_model not in seg_types and a1_model not in ("hybrid", "marketplace", "unknown", "not_applicable"):
                self.conflict("customer_model_mismatch", [AGENT_1, AGENT_3],
                              f"Agent 1 classified '{a1_model.upper()}', but Agent 3 segments are {sorted(t.upper() for t in seg_types)}.",
                              hint="Inspect primary evidence in Agent 5 to arbitrate.", cid="conf_customer_model_mismatch")

        # Free vs paid / missing tiers
        records = list(iter_list(a4, "pricing_records"))
        by_offering: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in records:
            by_offering[self.resolve(str(r.get("offering_link") or ""))].append(r)
        free_plan = _stringify((a4.get("free_offerings") or {}).get("free_plan")) if isinstance(a4.get("free_offerings"), dict) else ""
        for off in iter_list(a2, "offerings"):
            oid = str(off.get("offering_id") or "")
            prices = by_offering.get(oid, [])
            access = norm_enum(off.get("access_model"))
            if access in ("free", "freemium") and prices:
                paid_only = all(self._is_paid(r) for r in prices)
                if paid_only and free_plan in ("", UNKNOWN, NOT_APPLICABLE, "none", "no"):
                    self.conflict("free_vs_paid", [AGENT_2, AGENT_4],
                                  f"Agent 2 says '{off.get('name')}' is {access}, Agent 4 shows only paid prices for it.",
                                  hint="Check the pricing page for a free plan or trial.",
                                  evidence_ids=[e for r in prices for e in as_list(r.get("evidence_ids"))])
            if prices:
                packages = {_norm(_stringify(r.get("package_name"))) for r in prices}
                for tier in as_list(off.get("variants_and_tiers")):
                    tname = _norm(_stringify(tier.get("name") if isinstance(tier, dict) else tier))
                    if tname and not any(tname == p or tname in p or p in tname for p in packages if p):
                        self.conflict("tier_missing_from_pricing", [AGENT_2, AGENT_4],
                                      f"Tier '{tname}' of '{off.get('name')}' has no pricing record.",
                                      hint="Hidden tier, or tier sold by quote: confirm in evidence.", severity="minor")

        # Geography vs currency
        countries = set(self.agent1_countries())
        if countries:
            for r in records:
                cur = currency_code(str(r.get("currency") or ""))
                if cur and cur in CURRENCY_COUNTRIES and not (CURRENCY_COUNTRIES[cur] & countries):
                    self.conflict("geography_currency_mismatch", [AGENT_1, AGENT_4],
                                  f"Prices in {cur}, but Agent 1 markets are {sorted(countries)}.",
                                  hint="A market may be missing from Agent 1, or the price is regional.",
                                  evidence_ids=as_list(r.get("evidence_ids")), severity="minor")
                    break

        # Segments with no serving offering
        for s in segs:
            if not as_list(s.get("served_offering_candidate_ids") or s.get("served_offering_ids")):
                self.conflict("orphan_segment", [AGENT_3, AGENT_2],
                              f"Segment '{s.get('name') or s.get('segment_id')}' is served by no offering.",
                              hint="Map it to an offering or flag it as an orphan in the canonical profile.",
                              severity="minor")

        # Thesis deltas (Agent 0 vs specialists)
        for aid, env in self.outputs.items():
            tc = self.res(aid).get("thesis_comparison")
            if isinstance(tc, dict):
                for d in as_list(tc.get("disagrees")):
                    self.thesis_deltas.append({"agent_id": aid, "disagreement": d})
        primary = norm_enum(((thesis.get("business_classification") or {}) if isinstance(thesis.get("business_classification"), dict) else {}).get("primary") or "")
        if primary and a1_model and primary not in (a1_model, "unknown") and a1_model != "unknown":
            self.thesis_deltas.append({"agent_id": AGENT_1, "disagreement": {
                "point": "business_classification", "agent_0": primary.upper(), "agent_1": a1_model.upper()}})

    @staticmethod
    def _is_paid(rec: Dict[str, Any]) -> bool:
        try:
            return float(str(rec.get("amount")).replace(",", "")) > 0
        except (TypeError, ValueError):
            return rec.get("price_visibility") in ("custom_quote_only", "starting_at", "range")

    # ---------------------------------------------------------- 6. entity resolution
    def entity_resolution(self) -> None:
        def dupes(rows: List[Dict[str, Any]], id_key: str, kind: str, agent: str) -> None:
            seen: Dict[str, str] = {}
            for row in rows:
                rid = str(row.get(id_key) or "")
                names = [_stringify(row.get("name"))] + [_stringify(a) for a in as_list(row.get("aliases"))]
                for n in filter(None, (_norm(x) for x in names)):
                    if n in seen and seen[n] != rid:
                        self.duplicates.append({"kind": kind, "agent_id": agent, "name": n, "ids": [seen[n], rid]})
                    else:
                        seen.setdefault(n, rid)
        dupes(list(iter_list(self.res(AGENT_2), "offerings")), "offering_id", "offering", AGENT_2)
        dupes(list(iter_list(self.res(AGENT_3), "customer_segments")), "segment_id", "segment", AGENT_3)

    # ---------------------------------------------------------- 9. coverage + quality
    def coverage(self) -> None:
        capped = self.crawl_completeness < self.v.partial_crawl_threshold
        for aid, env in self.outputs.items():
            claims = self.claims_by_agent.get(aid, [])
            required = REQUIRED_DIMENSIONS.get(aid, [])
            dims = dimension_values(self.res(aid))
            unknown_dims = {u.dimension for u in env.unknowns}
            status: Dict[str, str] = {}
            for dim in required:
                dim_claims = [c for c in claims if c.dimension == dim]
                value = dims.get(dim)
                if any(c.verification_status == VerificationStatus.VERIFIED for c in dim_claims):
                    status[dim] = "supported"
                elif value == NOT_APPLICABLE:
                    status[dim] = "not_applicable"
                elif any(c.verification_status == VerificationStatus.CONFLICTED for c in dim_claims):
                    status[dim] = "conflicted"
                elif any(c.verification_status == VerificationStatus.PENDING_VERIFICATION for c in dim_claims):
                    status[dim] = "pending"
                elif dim_claims:
                    status[dim] = "insufficient_evidence"
                elif value == UNKNOWN or dim in unknown_dims:
                    status[dim] = "unknown"
                elif value not in (None, ""):
                    status[dim] = "unsupported_value"
                else:
                    status[dim] = "not_evaluated"
            if required:
                not_eval = [d for d, s in status.items() if s == "not_evaluated"]
                if not_eval and env.status != "failed":
                    self.schema_report.setdefault(aid, []).append(
                        f"{len(not_eval)} required dimension(s) not evaluated: {', '.join(not_eval[:10])}")
                evaluated = sum(1 for s in status.values() if s != "not_evaluated")
                supported = sum(1 for s in status.values() if s in ("supported", "not_applicable"))
                insufficient = sum(1 for s in status.values() if s in ("unknown", "insufficient_evidence"))
                ratio = supported / len(required)
            else:
                evaluated = len({c.dimension for c in claims} | unknown_dims)
                supported = len({c.dimension for c in claims if c.verification_status == VerificationStatus.VERIFIED})
                insufficient = len(unknown_dims)
                ratio = supported / evaluated if evaluated else 0.0
            if capped:
                ratio = min(ratio, self.crawl_completeness)
            if env.status == "failed":
                ratio = 0.0
            self.dimension_status[aid] = status
            self.coverage_summary[aid] = CoverageMetrics(
                required_dimensions=len(required) or evaluated, evaluated_dimensions=evaluated,
                supported_dimensions=supported, insufficient_evidence_dimensions=insufficient,
                coverage_ratio=round(ratio, 3))
            n = len(claims)
            with_ev = sum(1 for c in claims if c.evidence_ids)
            quoted = sum(1 for c in claims if c.supporting_quote and quote_in_evidence(c.supporting_quote, self.ev_text(c.evidence_ids)))
            conflicted = sum(1 for c in claims if c.verification_status == VerificationStatus.CONFLICTED)
            self.quality[aid] = QualityMetrics(
                schema_valid=aid not in self.schema_report and env.status != "failed",
                evidence_completeness=round(with_ev / n, 3) if n else 0.0,
                source_quality=round(quoted / n, 3) if n else 0.0,
                consistency=round(1 - conflicted / n, 3) if n else 1.0,
            )

    # ---------------------------------------------------------- 8 + 11. freshness, routing, report
    def report(self) -> ValidatorReport:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=self.v.max_evidence_age_days)
        stale_ids: List[str] = []
        for ev in self.evidence_store:
            try:
                dt = datetime.fromisoformat(ev.collected_at.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < cutoff:
                    stale_ids.append(ev.evidence_id)
            except Exception:  # noqa: BLE001 - unparsable dates are reported, not fatal
                stale_ids.append(ev.evidence_id)
        stale_pages = [{"page_id": p.page_id, "url": p.url, "copyright_year": p.copyright_year}
                       for p in self.pages.values()
                       if p.copyright_year and p.copyright_year < now.year - self.v.stale_copyright_years]

        routing: Dict[str, Any] = {"per_agent": {}}
        total_req = granted_req = useless = missing = routed_total = 0
        for aid, env in self.outputs.items():
            reqs = env.evidence_requests
            g = sum(1 for r in reqs if r.granted)
            u = sum(len(fb.useless_page_ids) for fb in env.routing_feedback)
            m = sum(len(fb.missing_page_ids) for fb in env.routing_feedback)
            key = {AGENT_1: "agent_1_discovery", AGENT_2: "agent_2_offering", AGENT_3: "agent_3_customer",
                   AGENT_4: "agent_4_commercial"}.get(aid)
            routed = len((self.routes.get(key) or {}).get("page_ids") or []) if key else 0
            routing["per_agent"][aid] = {
                "evidence_requests": len(reqs), "granted": g, "useless_pages_flagged": u,
                "missing_pages_flagged": m, "routed_pages": routed,
                "noise_ratio": round(u / routed, 3) if routed else None,
                "routing_recall_proxy": round(1 - min(1.0, (g + m) / routed), 3) if routed else None,
            }
            total_req += len(reqs)
            granted_req += g
            useless += u
            missing += m
            routed_total += routed
        routing.update({
            "total_evidence_requests": total_req, "granted_evidence_requests": granted_req,
            "useless_pages_flagged": useless, "missing_pages_flagged": missing,
            "noise_ratio": round(useless / routed_total, 3) if routed_total else None,
            "routing_recall_proxy": round(1 - min(1.0, (granted_req + missing) / routed_total), 3) if routed_total else None,
        })

        corrected = {aid: res for aid, res in self.results.items() if aid != AGENT_0}
        return ValidatorReport(
            verified_claims=self.verified,
            pending_claims=self.pending,
            rejected_claims=self.rejected,
            conflicts=self.conflicts,
            id_mappings=self.id_mappings,
            thesis_deltas=self.thesis_deltas,
            coverage_summary=self.coverage_summary,
            freshness_report={
                "max_evidence_age_days": self.v.max_evidence_age_days,
                "stale_evidence_count": len(stale_ids),
                "stale_evidence_ids": stale_ids[:50],
                "stale_copyright_pages": stale_pages[:50],
            },
            routing_quality_report=routing,
            crawl_completeness_capped=self.crawl_completeness < self.v.partial_crawl_threshold,
            schema_report=self.schema_report,
            rule_violations=self.violations,
            entity_duplicates=self.duplicates,
            unresolved_price_links=self.unresolved_links,
            agent_quality=self.quality,
            agent_status={aid: env.status for aid, env in self.outputs.items()},
            dimension_status=self.dimension_status,
            corrected_outputs=corrected,
        )


def grounding_summary(report: ValidatorReport) -> Dict[str, Any]:
    claims = report.verified_claims + report.pending_claims
    total = len(claims) + sum(1 for r in report.rejected_claims if r.get("reason") == "HYPOTHESIS_NOT_ALLOWED")
    hallucinated = sum(1 for r in report.rejected_claims if r.get("reason") == "HALLUCINATED_EVIDENCE_ID")
    return {
        "claims": total,
        "verified": len(report.verified_claims),
        "grounding_pass_rate": round(len(report.verified_claims) / total, 3) if total else None,
        "hallucinated_evidence_id_rate": round(hallucinated / total, 3) if total else 0.0,
    }


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
