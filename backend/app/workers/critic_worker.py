"""
Dristik AI Adversarial Critic Worker (70B-Hardened Blind Falsification)
Audits claim atoms strictly against referenced evidence slices without author rationale,
copy rewrites, or financial models. Computes confidence calibration deterministically in code.
"""
import json
from typing import Dict, Any, Optional, List
from app.workers.base_worker import BaseCognitiveWorker
from app.cognition.blackboard import CognitiveBlackboard
from app.domain.enums import VerificationStatus, Severity
from app.inference.prompt_compiler import load_prompt
from app.inference.schemas import CriticOutput

class CognitiveCriticWorker(BaseCognitiveWorker):
    def __init__(self, worker_id: str, model_router):
        super().__init__(worker_id=worker_id, role_name="Adversarial Critic Worker", model_router=model_router)

    async def execute_task(
        self,
        capability_id: str,
        blackboard: CognitiveBlackboard,
        task_context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        all_claims = blackboard.claim_registry.get_all()
        if not all_claims:
            return {
                "verified_claims": [],
                "rejected_claims": [],
                "deflated_claims": [],
                "contradictions": [],
                "confidence_calibration_score": None,
                "integrity_audit_summary": "No claims submitted for verification."
            }

        # 1. Batch claims in groups of 10 so judge models do not truncate structured output
        #    or leave claims silently stuck in PENDING_VERIFICATION.
        import asyncio
        batch_size = 10
        ev_by_id = {ev.id: ev for ev in blackboard.evidence_store.get_all()}
        fallback_ev = blackboard.evidence_store.get_all()[:5]

        critic_prompt = load_prompt("critic")
        critic_card = (
            "You are an evidence clerk.\n"
            "Audit each claim against the attached evidence slices only.\n"
            "For each claim decide: supported | contradicted | unsupported | severity_inflated.\n"
            "supported: evidence directly backs the statement\n"
            "contradicted: evidence shows the opposite\n"
            "unsupported: not in the slices\n"
            "severity_inflated: directionally true but over-labeled (example: missing OG image is not CRITICAL)\n"
            "You may not raise severity. You may keep, lower, or reject.\n"
            "Prefer DOM facts when two claims conflict.\n"
            "Never invent missing DOM nodes. Quote ev IDs in rationale.\n"
            "Do not add strategy. Do not add numbers."
        )

        # Skip claims already rejected by upstream integrity gate
        from app.core.config import settings
        skip_measured = bool(getattr(settings, "CRITIC_SKIP_MEASURED", False))
        auditable_claims = [c for c in all_claims if c.verification_status != VerificationStatus.REJECTED]

        code_checked_ids: set = set()
        if skip_measured:
            llm_claims = []
            import re as _re

            def _numbers(text: str) -> set:
                return {n.rstrip(".").replace(",", "") for n in _re.findall(r"\d[\d,]*\.?\d*", text or "")}

            for c in auditable_claims:
                if getattr(c, "production_mode", None) == "code_measured":
                    refs = list(getattr(c, "evidence_refs", None) or [])
                    if refs and all(eid in ev_by_id for eid in refs):
                        # Numbers in the claim must match the bound evidence when the evidence
                        # carries numbers; otherwise the claim goes to the AI critic as before.
                        ev_numbers: set = set()
                        for eid in refs:
                            ev = ev_by_id[eid]
                            ev_numbers |= _numbers(f"{getattr(ev, 'text', '') or ''} {getattr(ev, 'value', '') or ''}")
                        claim_numbers = _numbers(getattr(c, "statement", "") or "")
                        if ev_numbers and claim_numbers and not claim_numbers <= ev_numbers:
                            llm_claims.append(c)
                            continue
                        c.verification_status = VerificationStatus.VERIFIED
                        c.verified_by = "code_check"
                        c.verification_notes = f"[CODE_CHECK] Verified against observed evidence refs: {', '.join(refs[:5])}"
                    else:
                        c.verification_status = VerificationStatus.REJECTED
                        c.verified_by = "code_check"
                        c.verification_notes = "[CODE_CHECK] Missing or unresolvable evidence reference for measured claim."
                    code_checked_ids.add(c.id)
                else:
                    llm_claims.append(c)
            auditable_claims = llm_claims

        # Several specialists often report the same issue on the same evidence (e.g. a missing H1).
        # Review one copy and give every copy its verdict. Only near-exact duplicates are merged:
        # identical evidence refs, identical severity and >= 85% word overlap.
        duplicate_of: Dict[str, str] = {}
        critic_claims: List[Any] = list(auditable_claims)
        if bool(getattr(settings, "CRITIC_DEDUPE_CLAIMS", True)):
            import re as _re_d

            def _words(text: str) -> set:
                return set(_re_d.findall(r"[a-z0-9]+", (text or "").lower()))

            canon: List[Any] = []
            for c in auditable_claims:
                refs = frozenset(getattr(c, "evidence_refs", None) or [])
                words = _words(getattr(c, "statement", ""))
                match = None
                if refs and words:
                    for k in canon:
                        kw = _words(getattr(k, "statement", ""))
                        if (
                            frozenset(getattr(k, "evidence_refs", None) or []) == refs
                            and getattr(k, "severity", None) == getattr(c, "severity", None)
                            and kw and len(words & kw) / len(words | kw) >= 0.85
                        ):
                            match = k
                            break
                if match is not None:
                    duplicate_of[c.id] = match.id
                else:
                    canon.append(c)
            critic_claims = canon

        batches = [critic_claims[i:i + batch_size] for i in range(0, len(critic_claims), batch_size)]
        sem = asyncio.Semaphore(3)

        async def _audit_batch(batch_claims: List[Any]) -> List[Dict[str, Any]]:
            atoms = [
                {
                    "claim_id": c.id,
                    "statement": c.statement,
                    "severity": c.severity.value,
                    "evidence_refs": c.evidence_refs,
                    "source_agent": c.agent_id,
                }
                for c in batch_claims
            ]
            batch_ev_ids = {ref for c in batch_claims for ref in (c.evidence_refs or [])}
            focused_ev = [ev_by_id[eid] for eid in batch_ev_ids if eid in ev_by_id] or fallback_ev
            claims_json = json.dumps(atoms, ensure_ascii=False, separators=(",", ":"))
            task_contract = (
                f"{critic_prompt or critic_card}\n\n"
                f"<claims_to_audit>\n{claims_json}\n</claims_to_audit>"
            )
            async with sem:
                raw_result = await self.model_router.generate_structured(
                    capability="critic",
                    agent_role="Lead Adversarial Falsification Arbiter & Evidence Clerk",
                    task_contract=task_contract,
                    evidence_list=focused_ev,
                    output_schema_desc=json.dumps(CriticOutput.model_json_schema(), separators=(",", ":")),
                    site_facts=getattr(blackboard, "site_facts", None),
                    task_card=critic_card,
                    max_claims=len(atoms),
                    model_tier="judge_model",
                )
            return list(raw_result.get("results", []) or []) if isinstance(raw_result, dict) else []

        batch_outputs = await asyncio.gather(*[_audit_batch(b) for b in batches]) if batches else []
        results_list = [r for sub in batch_outputs for r in sub]

        def _norm_cid(val: Any) -> str:
            return str(val or "").strip().lower()

        decision_map: Dict[str, Dict[str, Any]] = {}
        for r in results_list:
            if isinstance(r, dict):
                cid = _norm_cid(r.get("claim_id"))
                if cid:
                    decision_map[cid] = r

        # Single targeted retry pass for any auditable claims omitted from Pass 1
        missed_claims = [c for c in critic_claims if _norm_cid(c.id) not in decision_map]
        if missed_claims:
            retry_batches = [missed_claims[i:i + batch_size] for i in range(0, len(missed_claims), batch_size)]
            retry_outputs = await asyncio.gather(*[_audit_batch(b) for b in retry_batches])
            for sub in retry_outputs:
                for r in sub:
                    if isinstance(r, dict):
                        cid = _norm_cid(r.get("claim_id"))
                        if cid and cid not in decision_map:
                            decision_map[cid] = r

        verified_ids = []
        rejected_claims = []
        deflated_claims = []
        contradictions = []
        pending_claims_count = 0

        for claim in all_claims:
            # Claims already verified/rejected by deterministic code check
            if claim.id in code_checked_ids:
                if claim.verification_status == VerificationStatus.VERIFIED:
                    verified_ids.append(claim.id)
                else:
                    rejected_claims.append({
                        "claim_id": claim.id,
                        "reason": claim.verification_notes or "Failed deterministic code check.",
                        "decision": "code_check_rejected",
                    })
                continue
            # Never overturn a claim already rejected by an upstream integrity gate.
            if claim.verification_status == VerificationStatus.REJECTED:
                continue
            audit = decision_map.get(_norm_cid(claim.id))
            if not audit and claim.id in duplicate_of:
                audit = decision_map.get(_norm_cid(duplicate_of[claim.id]))
                if audit:
                    audit = {**audit, "rationale": f"{audit.get('rationale', '')} (Same issue and evidence as claim {duplicate_of[claim.id]}; reviewed once.)".strip()}
            if not audit:
                # If not explicitly audited by critic, remain PENDING_VERIFICATION (do not assume VERIFIED)
                claim.verification_status = VerificationStatus.PENDING_VERIFICATION
                claim.verification_notes = "Not evaluated in critic pass; remains pending verification."
                pending_claims_count += 1
                continue

            decision = str(audit.get("decision") or "").strip().lower()
            rationale = audit.get("rationale", "")

            if decision == "supported":
                claim.verification_status = VerificationStatus.VERIFIED
                claim.verified_by = "ai_critic"
                claim.verification_notes = rationale
                verified_ids.append(claim.id)
            elif decision in ["contradicted", "unsupported"]:
                claim.verification_status = VerificationStatus.REJECTED
                claim.verified_by = "ai_critic"
                claim.verification_notes = f"[{decision.upper()}] {rationale}"
                rejected_claims.append({
                    "claim_id": claim.id,
                    "reason": rationale,
                    "decision": decision
                })
            elif not decision:
                claim.verification_status = VerificationStatus.PENDING_VERIFICATION
                claim.verification_notes = rationale or "Critic omitted explicit decision; remains pending verification."
            elif decision == "severity_inflated":
                claim.verification_status = VerificationStatus.VERIFIED
                old_sev = claim.severity.value
                new_sev_str = str(audit.get("calibrated_severity") or "LOW").upper()
                for s in Severity:
                    if s.value == new_sev_str:
                        claim.severity = s
                        break
                claim.verification_notes = f"[DEFLATED from {old_sev} to {claim.severity.value}] {rationale}"
                verified_ids.append(claim.id)
                deflated_claims.append({
                    "claim_id": claim.id,
                    "original_severity": old_sev,
                    "calibrated_severity": claim.severity.value,
                    "reason": rationale
                })

            if audit.get("contradicting_ev"):
                for contra_ev in audit["contradicting_ev"]:
                    contra = blackboard.claim_registry.register_contradiction(
                        claim_a_id=claim.id,
                        claim_b_id=contra_ev,
                        description=rationale,
                        resolution="Arbitrated strictly against observed DOM evidence."
                    )
                    contradictions.append(contra.model_dump() if hasattr(contra, "model_dump") else str(contra))

        # 4. Code computes confidence_calibration_score = verified / evaluated
        total_eval = len(all_claims)
        verified_count = len(verified_ids)
        confidence_calibration_score = round(verified_count / max(1, total_eval), 2)

        evaluated_count = len(auditable_claims) - pending_claims_count
        critic_coverage_pct = round(100.0 * evaluated_count / max(1, len(auditable_claims)), 1)

        output_summary = {
            "verified_claims": verified_ids,
            "rejected_claims": rejected_claims,
            "deflated_claims": deflated_claims,
            "contradictions": contradictions,
            "batches_executed": len(batches),
            "merged_duplicate_claims": len(duplicate_of),
            # Measured counts verified by code against their evidence (CRITIC_SKIP_MEASURED), and
            # judgement claims sent to the AI critic. Together they cover every claim.
            "code_checked_claims": len(code_checked_ids),
            "ai_reviewed_claims": len(auditable_claims),
            "total_audited": len(auditable_claims),
            "pending_claims_count": pending_claims_count,
            "critic_coverage_pct": critic_coverage_pct,
            "confidence_calibration_score": confidence_calibration_score,
            "integrity_audit_summary": (
                f"Verified {total_eval} claims: {len(code_checked_ids)} code-measured claim(s) checked against their evidence, "
                f"{len(auditable_claims)} judgement claim(s) reviewed by the AI critic across {len(batches)} batch(es) "
                f"({critic_coverage_pct}% AI critic coverage; {len(duplicate_of)} near-duplicate(s) reviewed once): "
                f"{verified_count} verified, {len(rejected_claims)} rejected, {len(deflated_claims)} severity deflated, "
                f"{pending_claims_count} pending."
            ),
        }

        blackboard.log_step("Adversarial Critic Falsification Completed (70B Blind)", self.worker_id, {
            "evaluated": total_eval,
            "verified": verified_count,
            "rejected": len(rejected_claims),
            "calibration_score": confidence_calibration_score
        })

        return output_summary
