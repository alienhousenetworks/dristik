"""GEO Content Studio: research → generation → quality gates → review lifecycle → publishing → performance.

Lifecycle: DRAFT → IN_REVIEW → (CHANGES_REQUESTED | APPROVED | REJECTED); APPROVED → PUBLISHED | PUBLISH_FAILED;
any → ARCHIVED. Approval is bound to one version (by number and SHA-256): editing after approval returns the
piece to DRAFT. Submitting needs the hard gates to pass on the current version; publishing re-checks evidence
and brand facts against the brand registry as it is at that moment.

Gates never pass because generation finished: each returns its own findings, and the generation gate only
records what the model produced.
"""
from __future__ import annotations

import asyncio
import difflib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.geo_studio import evidence, formats, research, store
from app.geo_studio.store import j, lj, new_id, now, sha

logger = logging.getLogger(__name__)
STATUSES = ("DRAFT", "IN_REVIEW", "CHANGES_REQUESTED", "APPROVED", "REJECTED", "PUBLISHED", "PUBLISH_FAILED", "ARCHIVED")
EDITABLE = ("DRAFT", "CHANGES_REQUESTED", "APPROVED", "PUBLISHED", "PUBLISH_FAILED", "REJECTED")
GATES = [("research", "Research", True), ("generation", "Content generation", True), ("seo", "SEO validation", False),
         ("geo", "GEO validation", False), ("citation", "Citation readiness", False), ("brand", "Brand FactCheck", True),
         ("duplicate", "Duplicate content check", True), ("cannibalisation", "Competing pages on your site", False), ("evidence", "Evidence validation", True), ("approval", "Human approval", True),
         ("publishing", "Publishing", False)]
HARD = {k for k, _, hard in GATES if hard and k not in ("approval",)}
PUBLISH_CREDITS = 15


class Invalid(Exception):
    def __init__(self, message: str, detail: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.detail = detail or {}


# ------------------------------------------------------------------------------ reads
def _content(org: str, pid: str, cid: str) -> Dict[str, Any]:
    c = store.one("SELECT * FROM gs_content WHERE org_id=? AND project_id=? AND content_id=?", (org, pid, cid))
    if not c:
        raise KeyError(cid)
    return c


def _version(cid: str, v: int) -> Dict[str, Any]:
    r = store.one("SELECT * FROM gs_versions WHERE content_id=? AND version=?", (cid, v), ("generation_json", "gates_json", "evidence_json"))
    if not r:
        raise KeyError(f"{cid}@{v}")
    return r


def _research(rid: Optional[str]) -> Optional[Dict[str, Any]]:
    if not rid:
        return None
    r = store.one("SELECT * FROM gs_research WHERE research_id=?", (rid,), ("request_json", "result_json"))
    return r["result"] if r else None


def public_research(res: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not res:
        return None
    out = {k: v for k, v in res.items() if k != "corpus"}
    out["corpus_pages"] = [{"url": c["url"], "origin": c["origin"], "chars": len(c["text"])} for c in res.get("corpus") or []]
    return out


def list_content(org: str, pid: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM gs_content WHERE org_id=? AND project_id=?", [org, pid]
    if status:
        q += " AND status=?"
        a.append(status)
    rows = store.select(q + " ORDER BY updated_at DESC", a)
    for r in rows:
        v = store.one("SELECT gates_json FROM gs_versions WHERE content_id=? AND version=?", (r["content_id"], r["current_version"]), ("gates_json",))
        g = (v or {}).get("gates") or {}
        r["gate_summary"] = {k: (g.get("gates") or {}).get(k, {}).get("status") for k, _, _ in GATES} if g else None
    return rows


def get(org: str, pid: str, cid: str) -> Dict[str, Any]:
    c = _content(org, pid, cid)
    c["versions"] = store.select("SELECT version, sha256, source, note, created_by, created_at, gates_run_at, length(markdown) chars "
                                 "FROM gs_versions WHERE content_id=? ORDER BY version DESC", (cid,))
    c["current"] = _version(cid, c["current_version"]) if c["current_version"] else None
    c["research"] = public_research(_research(c["research_id"]))
    c["reviews"] = store.select("SELECT * FROM gs_reviews WHERE content_id=? ORDER BY at DESC, rowid DESC", (cid,), ("detail_json",))
    c["publishes"] = publishes(org, pid, cid)
    c["format_spec"] = formats.FORMATS.get(c["format"])
    return c


def publishes(org: str, pid: str, cid: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM gs_publishes WHERE org_id=? AND project_id=?", [org, pid]
    if cid:
        q += " AND content_id=?"
        a.append(cid)
    rows = store.select(q + " ORDER BY created_at DESC, rowid DESC", a, ("verification_json", "result_json"))
    for r in rows:
        r.get("result", {}).pop("previous", None)  # captured content for rollback is not sent to the browser
    return rows


# ------------------------------------------------------------------------------ create, research, versions
def create(org: str, project: Dict[str, Any], actor: str, *, title: str, fmt: str, prompt: str = "", keyword: str = "", market: str = "",
           target_url: Optional[str] = None) -> Dict[str, Any]:
    if fmt not in formats.FORMATS:
        raise Invalid(f"Unknown format. Choose one of: {', '.join(formats.FORMATS)}.")
    if not (title or "").strip():
        raise Invalid("Give the piece a title.")
    if not (prompt or keyword).strip():
        raise Invalid("Give a target prompt or keyword: research needs one.")
    mode = "create"
    if target_url:
        from app.readiness.service import _is_own, _norm_url  # noqa: PLC2701

        try:
            target_url = _norm_url(target_url)
        except ValueError as exc:
            raise Invalid(str(exc))
        if not _is_own(project, target_url):
            raise Invalid("The target URL must be on one of this project's domains.")
        mode = "update"
    if fmt == "content_refresh" and not target_url:
        raise Invalid("A content refresh needs the URL of the page being refreshed.")
    cid = new_id("cnt")
    ts = now()
    store.insert("gs_content", {"content_id": cid, "org_id": org, "project_id": project["project_id"], "title": title.strip()[:200], "format": fmt,
                                "target_prompt": prompt.strip()[:500], "target_keyword": keyword.strip()[:200], "market": (market or "").upper()[:2],
                                "target_url": target_url, "mode": mode, "status": "DRAFT", "created_by": actor, "created_at": ts, "updated_at": ts})
    store.audit(org, project["project_id"], actor, "content.created", cid, {"format": fmt, "mode": mode})
    return get(org, project["project_id"], cid)


async def run_research(org: str, project: Dict[str, Any], cid: str, actor: str, *, use_paid_data: bool = False) -> Dict[str, Any]:
    c = _content(org, project["project_id"], cid)
    req = {"prompt": c["target_prompt"], "keyword": c["target_keyword"], "market": c["market"], "format": c["format"],
           "target_url": c["target_url"], "use_paid_data": use_paid_data}
    res = await research.build(org, project, prompt=c["target_prompt"], keyword=c["target_keyword"], market=c["market"], fmt=c["format"],
                               target_url=c["target_url"], actor=actor, use_paid_data=use_paid_data)
    rid = new_id("res")
    store.insert("gs_research", {"research_id": rid, "org_id": org, "project_id": project["project_id"], "content_id": cid, "request_json": j(req),
                                 "result_json": j(res), "created_by": actor, "created_at": now()})
    store.update("gs_content", "content_id", cid, {"research_id": rid, "updated_at": now()})
    store.audit(org, project["project_id"], actor, "content.researched", cid, {"research_id": rid, "summary": res["summary"],
                                                                               "sources": len(res["sources"]), "paid": use_paid_data})
    return public_research(res) or {}


def _new_version(org: str, pid: str, c: Dict[str, Any], markdown: str, schema: str, source: str, actor: str, *,
                 generation: Optional[Dict[str, Any]] = None, note: str = "") -> int:
    if c["status"] not in EDITABLE:
        raise Invalid({"IN_REVIEW": "The piece is in review. Withdraw it from review to edit.", "ARCHIVED": "Restore the piece to edit it."}
                      .get(c["status"], f"Cannot edit a piece in status {c['status']}."))
    if len(markdown) > 400_000:
        raise Invalid("The content is larger than 400 KB.")
    with store.conn() as db:
        db.execute("BEGIN IMMEDIATE")
        v = (db.execute("SELECT MAX(version) m FROM gs_versions WHERE content_id=?", (c["content_id"],)).fetchone()["m"] or 0) + 1
        db.execute("INSERT INTO gs_versions (content_id, version, markdown, schema_jsonld, sha256, source, generation_json, note, created_by, created_at) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?)", (c["content_id"], v, markdown, schema, sha(markdown + schema), source, j(generation or {}), note[:500], actor, now()))
        db.execute("COMMIT")
    to = "DRAFT"
    upd: Dict[str, Any] = {"current_version": v, "updated_at": now()}
    if c["status"] != to:
        upd["status"] = to
    store.update("gs_content", "content_id", c["content_id"], upd)
    if c["status"] != to:
        _review(org, pid, c, v, "edited", c["status"], to, actor, "A new version returns the piece to draft; earlier approval does not carry over."
                if c["status"] in ("APPROVED", "PUBLISHED") else "")
    store.audit(org, pid, actor, "content.version_created", c["content_id"], {"version": v, "source": source})
    return v


def _review(org: str, pid: str, c: Dict[str, Any], version: int, action: str, frm: str, to: str, actor: str, note: str = "",
            detail: Optional[Dict[str, Any]] = None) -> None:
    v = store.one("SELECT sha256 FROM gs_versions WHERE content_id=? AND version=?", (c["content_id"], version)) if version else None
    store.insert("gs_reviews", {"review_id": new_id("rev"), "content_id": c["content_id"], "org_id": org, "project_id": pid, "version": version,
                                "sha256": (v or {}).get("sha256", ""), "action": action, "from_status": frm, "to_status": to, "actor": actor,
                                "note": note[:2000], "detail_json": j(detail or {}), "at": now()})


def save_edit(org: str, pid: str, cid: str, actor: str, markdown: str, schema_jsonld: str = "", note: str = "") -> Dict[str, Any]:
    c = _content(org, pid, cid)
    if schema_jsonld.strip():
        try:
            json.loads(schema_jsonld)
        except ValueError:
            raise Invalid("The structured data is not valid JSON.")
    if not schema_jsonld.strip():
        # structured data is derived from the content and the approved profile, never typed values
        profile = ((_research(c["research_id"]) or {}).get("blocks") or {}).get("brand", {}).get("profile")
        schema_jsonld = _schema(c, markdown, profile)
    _new_version(org, pid, c, markdown, schema_jsonld, "edited", actor, note=note)
    return get(org, pid, cid)


# ------------------------------------------------------------------------------ generation
WRITER = """You write brand-safe content that AI answer engines can cite. Rules you must follow:
1. Use ONLY facts from APPROVED BRAND CLAIMS and CITABLE SOURCES below. Cite every factual statement inline:
   [C:<claim_id>] for an approved brand claim, [S#] for a research source. Put the marker at the end of the sentence.
2. Never invent statistics, citations, studies, testimonials, quotes, product specifications, prices or customer stories.
   If a point needs a fact you do not have, write [VERIFY: what must be confirmed] instead of a number or claim.
3. External sources describe the market or competitors; never present them as facts about the brand.
4. Do not add links except to URLs that appear in the sources.
5. Follow the brand tone, positioning, approved terminology; never use forbidden terminology; respect compliance restrictions.
6. Open each section with a direct, self-contained answer; use the structure for the format. Output Markdown only."""


def _schema(c: Dict[str, Any], markdown: str, profile: Optional[Dict[str, Any]]) -> str:
    """Structured data built from the content itself and the approved profile. No values are invented."""
    text = evidence.MARK.sub("", markdown)
    types = formats.FORMATS[c["format"]]["schema"]
    brand = (profile or {}).get("brand_name")
    graph: List[Dict[str, Any]] = []
    first_p = next((p.strip() for p in re.split(r"\n\s*\n", text) if p.strip() and not p.strip().startswith(("#", "-", "|", "["))), "")
    for t in types:
        if t in ("Article", "TechArticle"):
            graph.append({"@type": t, "headline": c["title"], "dateModified": now(), **({"url": c["target_url"]} if c["target_url"] else {}),
                          **({"publisher": {"@type": "Organization", "name": brand}, "author": {"@type": "Organization", "name": brand}} if brand else {})})
        elif t == "Product":
            graph.append({"@type": "Product", "name": c["title"], **({"description": first_p[:500]} if first_p else {}),
                          **({"brand": {"@type": "Brand", "name": brand}} if brand else {})})
        elif t == "Service":
            graph.append({"@type": "Service", "name": c["title"], **({"provider": {"@type": "Organization", "name": brand}} if brand else {})})
        elif t == "WebPage":
            graph.append({"@type": "WebPage", "name": c["title"], **({"url": c["target_url"]} if c["target_url"] else {})})
        elif t == "FAQPage":
            qa = []
            parts = re.split(r"^#{2,3}\s+(.+\?)\s*$", text, flags=re.M)
            for i in range(1, len(parts) - 1, 2):
                ans = next((p.strip() for p in re.split(r"\n\s*\n", parts[i + 1]) if p.strip() and not p.strip().startswith("#")), "")
                if ans and "[VERIFY" not in ans:
                    qa.append({"@type": "Question", "name": parts[i].strip(), "acceptedAnswer": {"@type": "Answer", "text": ans[:1000]}})
            if len(qa) >= 2:
                graph.append({"@type": "FAQPage", "mainEntity": qa[:15]})
    return json.dumps({"@context": "https://schema.org", "@graph": graph}, indent=2) if graph else ""


async def generate(org: str, project: Dict[str, Any], cid: str, actor: str, *, model: str = "platform", instructions: str = "",
                   max_cost_usd: float = 1.0) -> Dict[str, Any]:
    from app.brand_vault.knowledge import prompt_block
    from app.workflows import llm

    pid = project["project_id"]
    c = _content(org, pid, cid)
    if c["status"] not in EDITABLE:
        raise Invalid("Withdraw the piece from review (or restore it) before generating a new version.")
    res = _research(c["research_id"])
    if not res:
        raise Invalid("Run research first: the writer may only use researched and approved facts.")
    spec = formats.FORMATS[c["format"]]
    brand = res["blocks"]["brand"]
    k = {"profile": brand.get("profile"), "profile_version": brand.get("profile_version"), "registry_hash": brand.get("registry_hash"),
         "claims": brand.get("claims") or [], "reference": brand.get("reference") or [], "rules": brand.get("rules") or ""}
    system = WRITER + f"\n\nFORMAT: {spec['label']} (~{spec['words']} words). STRUCTURE: {spec['structure']}\n\n" + prompt_block(k)
    existing = next((x["text"] for x in res.get("corpus") or [] if x["origin"] == "customer_target"), "")
    user = "\n\n".join(x for x in [
        f"TITLE: {c['title']}", research.digest(res),
        f"EXISTING PAGE TO REFRESH (keep what is accurate, cite it as the customer page source):\n{existing[:8000]}" if existing else "",
        f"EXTRA INSTRUCTIONS: {instructions[:2000]}" if instructions.strip() else "", "Write the piece now."] if x)
    est = llm.estimate_cost(model, org, (len(system) + len(user)) // 4, min(8000, spec["words"] * 3))
    if est is not None and est > max_cost_usd:
        raise Invalid(f"This generation could cost ${est:.3f}, above the ${max_cost_usd:.2f} limit.")
    try:
        from app.data_platform.ai_ledger import ai_context

        with ai_context(org, feature="content_studio"):
            out = await llm.complete(org, model, system, user, max_tokens=min(8000, int(spec["words"] * 2.6) + 400), timeout_s=180)
    except llm.ModelUnavailable as exc:
        raise Invalid(str(exc))
    except asyncio.TimeoutError:
        raise Invalid("The model did not answer in time. Try again.")
    md = (out["text"] or "").strip()
    md = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", md)
    if not md:
        raise Invalid("The model returned no content.")
    gen = {"model": out.get("model"), "provider": out.get("provider"), "input_tokens": out["input_tokens"], "output_tokens": out["output_tokens"],
           "cost_usd": out.get("cost_usd"), "cost_basis": out.get("cost_basis"), "research_id": c["research_id"], "profile_version": k["profile_version"],
           "registry_hash": k["registry_hash"], "instructions": instructions[:2000]}
    v = _new_version(org, pid, c, md, _schema(c, md, k["profile"]), "generated", actor, generation=gen)
    await run_gates(org, project, cid, actor, version=v)
    return get(org, pid, cid)


# ------------------------------------------------------------------------------ gates
def _shingles(text: str, k: int = 8) -> set:
    w = re.findall(r"[a-z0-9']+", (text or "").lower())
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def _gate(status: str, summary: str, findings: Optional[List[Dict[str, Any]]] = None, **data: Any) -> Dict[str, Any]:
    return {"status": status, "summary": summary, "findings": findings or [], **data}


def _research_gate(res: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not res:
        return _gate("fail", "No research was run for this piece.", [{"severity": "fail", "message": "Run research before generating."}])
    f = [{"severity": "info" if b.get("status") == "ok" else "warn", "message": f"{k.replace('_', ' ')}: {b.get('status')}"
          + (f" ({b.get('reason')})" if b.get("reason") else "")} for k, b in res["blocks"].items()]
    usable = len(res["sources"]) + len(res["blocks"]["brand"].get("claims") or [])
    if not usable:
        return _gate("fail", "Research found nothing citable: no sources and no approved brand claims.", f)
    weak = [k for k in ("ai_cited", "competitor_pages", "brand") if res["blocks"][k].get("status") != "ok"]
    return _gate("warn" if weak else "pass", f"{len(res['sources'])} sources and {len(res['blocks']['brand'].get('claims') or [])} approved claims"
                 + (f"; missing: {', '.join(weak)}" if weak else ""), f, sources=len(res["sources"]))


def _generation_gate(v: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    md = v["markdown"]
    words = len(evidence.MARK.sub("", md).split())
    f = []
    for pat, msg in ((r"lorem ipsum|\bTODO\b|\[INSERT|\{\{|\bTBD\b", "Placeholder text left in the content."),
                     (r"(?i)as an ai (language )?model|i cannot|i'm sorry", "Model refusal or meta-commentary in the content.")):
        if re.search(pat, md):
            f.append({"severity": "fail", "message": msg})
    if words < spec["words"] * 0.4:
        f.append({"severity": "warn", "message": f"{words} words; the format targets about {spec['words']}."})
    gen = v.get("generation") or {}
    info = f"Written by {gen.get('provider')}/{gen.get('model')} ({gen.get('input_tokens')} in / {gen.get('output_tokens')} out tokens)" if gen else "Written or edited by a person"
    status = "fail" if any(x["severity"] == "fail" for x in f) else ("warn" if f else "pass")
    return _gate(status, f"{info}; {words} words. Completing generation is not a pass for any other gate.", f, words=words)


async def run_gates(org: str, project: Dict[str, Any], cid: str, actor: str, *, version: Optional[int] = None) -> Dict[str, Any]:
    from app.agent_pages.service import own_hosts
    from app.brand_vault import factcheck
    from app.content_studio.pipeline import ContentStudioPipeline
    from app.readiness import service as rs

    pid = project["project_id"]
    c = _content(org, pid, cid)
    vnum = version or c["current_version"]
    if not vnum:
        raise Invalid("There is no version to check yet.")
    v = _version(cid, vnum)
    res = _research(c["research_id"])
    spec = formats.FORMATS[c["format"]]
    md = v["markdown"]
    plain = evidence.strip_markers(md, (res or {}).get("sources") or [])
    gates: Dict[str, Dict[str, Any]] = {}
    gates["research"] = _research_gate(res)
    gates["generation"] = _generation_gate(v, spec)

    seo = ContentStudioPipeline.analyze_draft(plain, c["target_keyword"] or c["target_prompt"])
    gates["seo"] = _gate("pass" if seo["score"] >= 75 else "warn" if seo["score"] >= 50 else "fail", f"{seo['score']}/100 on {len(seo['checks'])} checks",
                         [{"severity": "warn", "message": ch["label"]} for ch in seo["checks"] if not ch["passed"]], score=seo["score"])

    prompts = [c["target_prompt"]] if c["target_prompt"] else []
    try:
        gd = await asyncio.to_thread(rs.grade_draft, org, project, actor, text=plain, title=c["title"],
                                     target_url=c["target_url"], prompts=prompts)
        g = gd["grade"]
        dims = g["result"]["dimensions"]
        weak = [{"severity": "warn", "message": f"{d['label']}: {ch['label']} — {ch['detail']}"} for d in dims.values()
                for ch in d["checks"] if ch["status"] == "fail" and d["key"] in ("parseability", "structured_data", "quotability", "trust")]
        ov = g["overall"]
        gates["geo"] = _gate("not_run" if ov is None else "pass" if ov >= 70 else "warn" if ov >= 50 else "fail",
                             f"AI readiness {ov if ov is not None else 'not scored'}/100 (draft grade {g['grade_id']})", weak[:15],
                             grade_id=g["grade_id"], score=ov, dimensions={k: d["score"] for k, d in dims.items()})
        if gd["prompts"]:
            cr = gd["prompts"][0]
            sc = cr.get("score")
            gates["citation"] = _gate("not_run" if sc is None else "pass" if sc >= 65 else "warn" if sc >= 45 else "fail",
                                      f"Citation readiness {sc}/100 for “{c['target_prompt']}” (a readiness score, not a probability)",
                                      [{"severity": "warn", "message": f"{fa['label']}: {fa['detail']}"} for fa in cr["factors"]
                                       if fa.get("score") is not None and fa["score"] < 50][:12], score=sc,
                                      factors=[{"key": fa["key"], "label": fa["label"], "score": fa.get("score")} for fa in cr["factors"]])
        else:
            gates["citation"] = _gate("not_run", "No target prompt, so citation readiness cannot be assessed.")
    except Exception as exc:  # noqa: BLE001 - a grader problem is a finding, not a pass
        gates["geo"] = _gate("fail", f"The readiness grader failed: {exc.__class__.__name__}: {str(exc)[:200]}")
        gates["citation"] = _gate("not_run", "Not assessed because the readiness grader failed.")

    claims = ((res or {}).get("blocks") or {}).get("brand", {}).get("claims") or []
    profile = ((res or {}).get("blocks") or {}).get("brand", {}).get("profile")
    if not res:
        from app.brand_vault.knowledge import knowledge

        k = await asyncio.to_thread(knowledge, org, pid, consumer="content_studio", actor=actor, query=c["target_prompt"], reference_limit=0)
        claims, profile = k["claims"], k["profile"]
    fc = await asyncio.to_thread(factcheck.check_text, org, project, plain)
    bad = [r for r in fc if r["status"] in ("CONTRADICTED", "OUTDATED")]
    comp = evidence.brand_compliance(md, profile, market=c["market"])
    bf = [{"severity": "fail", "message": f"{r['status'].title()}: “{r['statement'][:200]}” — {r['explanation']}", "claim_ids": r.get("claim_ids")} for r in bad]
    bf += [{"severity": x["severity"], "message": x["message"]} for x in comp["findings"]]
    unver = sum(1 for r in fc if r["status"] == "UNVERIFIABLE")
    gates["brand"] = _gate("fail" if bad or comp["status"] == "fail" else "warn" if comp["status"] == "warn" else "pass",
                           f"{len(bad)} conflict(s) with approved brand facts; {len(comp['findings'])} brand-rule finding(s); {unver} statement(s) the registry cannot judge",
                           bf, manual_checks=comp["manual_checks"], used_terms=comp["used_terms"])

    mine = _shingles(plain)
    dup_f = []
    worst = 0.0
    corpus = list((res or {}).get("corpus") or [])
    others = store.select("SELECT c.content_id, c.title, v.markdown FROM gs_content c JOIN gs_versions v ON v.content_id=c.content_id AND v.version=c.current_version "
                          "WHERE c.org_id=? AND c.project_id=? AND c.content_id != ? AND c.status != 'ARCHIVED'", (org, pid, cid))
    corpus += [{"url": f"studio:{o['content_id']}", "origin": "studio", "title": o["title"], "text": evidence.MARK.sub("", o["markdown"])} for o in others]
    for doc in corpus:
        if doc["origin"] == "customer_target" and c["mode"] == "update":
            continue  # an update is expected to overlap with the page it replaces
        other = _shingles(doc["text"])
        if not mine or not other:
            continue
        overlap = len(mine & other) / len(mine)
        worst = max(worst, overlap)
        limit_fail = 0.25 if doc["origin"] == "competitor" else 0.5
        if overlap >= limit_fail:
            dup_f.append({"severity": "fail", "message": f"{overlap:.0%} of 8-word passages also appear in {doc.get('title') or doc['url']}.", "url": doc["url"]})
        elif overlap >= 0.10:
            dup_f.append({"severity": "warn", "message": f"{overlap:.0%} overlap with {doc.get('title') or doc['url']}.", "url": doc["url"]})
    gates["duplicate"] = _gate("fail" if any(x["severity"] == "fail" for x in dup_f) else "warn" if dup_f else "pass",
                               f"Compared with {len(corpus)} page(s); highest overlap {worst:.0%}", dup_f, compared=len(corpus))

    from app.geo_studio import cannibalisation

    try:
        gates["cannibalisation"] = await asyncio.to_thread(
            cannibalisation.check, org, project.get("primary_domain") or "", keyword=c["target_keyword"] or c["target_prompt"] or "",
            title=c["title"], target_url=c["target_url"], mode=c["mode"])
    except Exception as exc:  # noqa: BLE001
        gates["cannibalisation"] = _gate("not_run", f"Competing-page check failed: {type(exc).__name__}.")

    approved_urls = set()
    for d in (profile or {}).get("official_domains") or []:
        approved_urls.add(d)
    ev = evidence.check(md, claims=claims, sources=(res or {}).get("sources") or [], own_hosts=own_hosts(project) | set((profile or {}).get("official_domains") or []),
                        approved_urls=approved_urls)
    gates["evidence"] = _gate(ev["status"], f"{ev['counts']['supported']} supported, {ev['counts']['unsupported']} unsupported, "
                                            f"{ev['counts']['needs_verification']} awaiting verification of {ev['counts']['checked']} factual statements",
                              [{"severity": r["severity"] or "warn", "message": f"“{r['text'][:180]}”: " + ("; ".join(r["problems"]) or
                                f"verify: {'; '.join(r['verification_requests'])}")} for r in ev["statements"] if r["state"] != "supported"],
                              counts=ev["counts"], method=ev["method"])
    gates["approval"] = _approval_gate(c, vnum)
    gates["publishing"] = _publishing_gate(org, pid, cid, vnum)
    blocking = [k for k in HARD if gates[k]["status"] == "fail"]
    advisory = [k for k, _, hard in GATES if not hard and gates[k]["status"] == "fail"]
    result = {"version": vnum, "sha256": v["sha256"], "run_at": now(), "run_by": actor, "gates": gates, "blocking": blocking, "advisory_failures": advisory,
              "ready_for_review": not blocking, "order": [k for k, _, _ in GATES], "labels": {k: lbl for k, lbl, _ in GATES}}
    store.update("gs_versions", "content_id", cid, {"gates_json": j(result), "gates_run_at": result["run_at"], "evidence_json": j(ev["statements"])},
                 "version=?", (vnum,))
    store.audit(org, pid, actor, "content.gates_run", cid, {"version": vnum, "blocking": blocking, "advisory_failures": advisory})
    return result


def _approval_gate(c: Dict[str, Any], vnum: int) -> Dict[str, Any]:
    if c["approved_version"] == vnum and c["status"] in ("APPROVED", "PUBLISHED", "PUBLISH_FAILED"):
        r = store.one("SELECT actor, at FROM gs_reviews WHERE content_id=? AND action='approved' AND version=? ORDER BY at DESC", (c["content_id"], vnum))
        return _gate("pass", f"Approved by {(r or {}).get('actor')} at {(r or {}).get('at')}")
    return _gate("pending", {"IN_REVIEW": "Waiting for a reviewer.", "CHANGES_REQUESTED": "Changes were requested.", "REJECTED": "Rejected."}
                 .get(c["status"], "Not yet submitted for review."))


def _publishing_gate(org: str, pid: str, cid: str, vnum: int) -> Dict[str, Any]:
    p = store.one("SELECT * FROM gs_publishes WHERE content_id=? AND version=? ORDER BY created_at DESC, rowid DESC", (cid, vnum), ("verification_json",))
    if not p:
        return _gate("pending", "Not published.")
    ver = p.get("verification") or {}
    if p["status"] == "live" and ver.get("status") == "verified":
        return _gate("pass", f"Live and verified at {p['published_url']}")
    if p["status"] in ("live", "submitted"):
        return _gate("warn", f"{p['status']}; verification: {ver.get('status') or 'not run'} ({ver.get('detail') or ''})")
    if p["status"] in ("draft_created", "pending_merge", "scheduled"):
        return _gate("pending", f"{p['status'].replace('_', ' ')}: {p.get('message') or ''}")
    return _gate("fail", f"{p['status']}: {p.get('message') or ''}")


# ------------------------------------------------------------------------------ lifecycle
def _gates_for(cid: str, vnum: int) -> Optional[Dict[str, Any]]:
    return _version(cid, vnum).get("gates")


def transition(org: str, pid: str, cid: str, actor: str, action: str, note: str = "", *, acknowledge_advisory: bool = False) -> Dict[str, Any]:
    c = _content(org, pid, cid)
    st, v = c["status"], c["current_version"]
    allowed = {"submit": ("DRAFT", "CHANGES_REQUESTED"), "withdraw": ("IN_REVIEW",), "request_changes": ("IN_REVIEW",), "approve": ("IN_REVIEW",),
               "reject": ("IN_REVIEW",), "archive": tuple(s for s in STATUSES if s != "ARCHIVED"), "restore": ("ARCHIVED", "REJECTED")}
    if action not in allowed:
        raise Invalid("Unknown action.")
    if st not in allowed[action]:
        raise Invalid(f"Cannot {action.replace('_', ' ')} a piece that is {st.replace('_', ' ').lower()}.")
    detail: Dict[str, Any] = {}
    if action == "submit":
        if not v:
            raise Invalid("Write or generate a version first.")
        g = _gates_for(cid, v)
        if not g or g.get("version") != v:
            raise Invalid("Run the quality gates on the current version first.")
        if g["blocking"]:
            raise Invalid("These gates must pass before review: " + ", ".join(g["labels"][k] for k in g["blocking"]) + ".", {"blocking": g["blocking"]})
        to = "IN_REVIEW"
        detail = {"gates_run_at": g["run_at"], "advisory_failures": g["advisory_failures"]}
    elif action == "withdraw":
        to = "DRAFT"
    elif action == "request_changes":
        if len(note.strip()) < 5:
            raise Invalid("Say what needs to change.")
        to = "CHANGES_REQUESTED"
    elif action == "reject":
        if len(note.strip()) < 5:
            raise Invalid("Say why it is rejected.")
        to = "REJECTED"
    elif action == "approve":
        g = _gates_for(cid, v)
        if not g or g.get("version") != v or g["blocking"]:
            raise Invalid("The current version has not passed the hard gates; it cannot be approved.")
        if g["advisory_failures"] and not (acknowledge_advisory and len(note.strip()) >= 10):
            raise Invalid("Some advisory gates failed (" + ", ".join(g["labels"][k] for k in g["advisory_failures"]) +
                          "). Approve with acknowledgement and a note of at least 10 characters.", {"advisory_failures": g["advisory_failures"]})
        to = "APPROVED"
        detail = {"advisory_failures_acknowledged": g["advisory_failures"], "gates_run_at": g["run_at"]}
    elif action == "archive":
        if store.one("SELECT 1 x FROM gs_publishes WHERE content_id=? AND status='scheduled'", (cid,)):
            store.update("gs_publishes", "content_id", cid, {"status": "cancelled", "message": "Cancelled: the piece was archived."}, "status='scheduled'")
        to = "ARCHIVED"
    else:  # restore
        to = "DRAFT"
    upd: Dict[str, Any] = {"status": to, "updated_at": now()}
    if to == "APPROVED":
        upd["approved_version"] = v
    store.update("gs_content", "content_id", cid, upd)
    _review(org, pid, c, v, {"submit": "submitted", "withdraw": "withdrawn", "request_changes": "changes_requested", "approve": "approved",
                             "reject": "rejected", "archive": "archived", "restore": "restored"}[action], st, to, actor, note, detail)
    store.audit(org, pid, actor, f"content.{action}", cid, {"version": v, "from": st, "to": to})
    return get(org, pid, cid)


def review_queue(org: str, pid: str) -> List[Dict[str, Any]]:
    rows = store.select("SELECT * FROM gs_content WHERE org_id=? AND project_id=? AND status IN ('IN_REVIEW','CHANGES_REQUESTED','APPROVED') ORDER BY updated_at",
                        (org, pid))
    for r in rows:
        g = _gates_for(r["content_id"], r["current_version"]) if r["current_version"] else None
        r["gates"] = {k: v["status"] for k, v in (g or {}).get("gates", {}).items()}
        r["advisory_failures"] = (g or {}).get("advisory_failures", [])
        sub = store.one("SELECT actor, at FROM gs_reviews WHERE content_id=? AND action='submitted' ORDER BY at DESC", (r["content_id"],))
        r["submitted_by"], r["submitted_at"] = (sub or {}).get("actor"), (sub or {}).get("at")
    return rows


def diff(org: str, pid: str, cid: str, a: int, b: int) -> Dict[str, Any]:
    _content(org, pid, cid)
    va, vb = _version(cid, a), _version(cid, b)
    lines = list(difflib.unified_diff(va["markdown"].splitlines(), vb["markdown"].splitlines(), f"v{a}", f"v{b}", lineterm="", n=2))
    added = sum(1 for x in lines if x.startswith("+") and not x.startswith("+++"))
    removed = sum(1 for x in lines if x.startswith("-") and not x.startswith("---"))
    return {"from": a, "to": b, "diff": lines[:3000], "added": added, "removed": removed,
            "schema_changed": va["schema_jsonld"] != vb["schema_jsonld"]}


# ------------------------------------------------------------------------------ publishing
def integrations(org: str) -> List[Dict[str, Any]]:
    from app.connectors.store import connector_store
    from app.geo_studio.publishers import CMS_PROVIDERS, SUPPORTED

    out = []
    for i in connector_store.list_integrations(org):
        prov = str(getattr(i.provider, "value", i.provider))
        if prov in CMS_PROVIDERS:
            out.append({"integration_id": i.integration_id, "name": i.name, "provider": prov, "target_url": i.target_url,
                        "status": str(getattr(i.status, "value", i.status)), "native": prov in SUPPORTED, "settings": {k: v for k, v in (i.settings or {}).items()
                        if k in ("content_type", "publish_status", "collection_id", "collection_path", "body_field", "content_dir")}})
    return out


def _publish_request(c: Dict[str, Any], v: Dict[str, Any], res: Optional[Dict[str, Any]], publish_id: str) -> Dict[str, Any]:
    from app.geo_studio.publishers import render_html, slug_of

    md = evidence.strip_markers(v["markdown"], (res or {}).get("sources") or [])
    body = re.sub(r"^#\s+.+\n+", "", md, count=1)  # the CMS renders the title
    return {"publish_id": publish_id, "content_id": c["content_id"], "version": v["version"], "mode": c["mode"], "format": c["format"], "title": c["title"],
            "slug": slug_of(c["title"]), "target_url": c["target_url"], "markdown": md, "html": render_html(body, v["schema_jsonld"])}


def _integration(org: str, iid: str) -> Tuple[Any, Any]:
    from app.connectors.store import connector_store

    integ = connector_store.get_integration_for_org(iid, org)
    conn = connector_store.get_connector_for_org(iid, org) if integ else None
    if not integ or not conn:
        raise KeyError(iid)
    return integ, conn


def preview(org: str, pid: str, cid: str, integration_id: str) -> Dict[str, Any]:
    from app.geo_studio.publishers import preview as pv

    c = _content(org, pid, cid)
    if not c["current_version"]:
        raise Invalid("Nothing to preview yet.")
    integ, _ = _integration(org, integration_id)
    return pv(integ, _publish_request(c, _version(cid, c["current_version"]), _research(c["research_id"]), "preview"))


async def publish(org: str, project: Dict[str, Any], cid: str, actor: str, integration_id: str, *, when: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    c = _content(org, pid, cid)
    if c["status"] not in ("APPROVED", "PUBLISH_FAILED", "PUBLISHED") or c["approved_version"] != c["current_version"]:
        raise Invalid("Only the approved version can be published. Submit the current version for review and get it approved.")
    integ, _conn = _integration(org, integration_id)
    pub_id = new_id("pub")
    base = {"publish_id": pub_id, "content_id": cid, "org_id": org, "project_id": pid, "version": c["approved_version"], "integration_id": integration_id,
            "provider": str(getattr(integ.provider, "value", integ.provider)), "operation": c["mode"], "created_by": actor, "created_at": now()}
    if when:
        try:
            at = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            raise Invalid("The schedule time must be an ISO date-time.")
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if at > datetime.now(timezone.utc) + timedelta(minutes=1):
            store.insert("gs_publishes", {**base, "status": "scheduled", "scheduled_for": now(at), "message": f"Scheduled by {actor}."})
            store.audit(org, pid, actor, "content.publish_scheduled", cid, {"publish_id": pub_id, "at": now(at)})
            return get(org, pid, cid)
    from app.workspace import run_lease

    lease = run_lease.acquire(f"publish:{cid}")  # a second click must not post and charge twice
    if lease is None:
        raise Invalid("This piece is already being published.")
    try:
        store.insert("gs_publishes", {**base, "status": "running"})
        await execute_publish(org, project, pub_id, actor)
    finally:
        lease.release()
    return get(org, pid, cid)


async def execute_publish(org: str, project: Dict[str, Any], pub_id: str, actor: str) -> Dict[str, Any]:
    from app.agent_pages.service import own_hosts
    from app.brand_vault import factcheck
    from app.geo_studio import publishers

    pid = project["project_id"]
    p = store.one("SELECT * FROM gs_publishes WHERE publish_id=? AND org_id=? AND project_id=?", (pub_id, org, pid))
    if not p:
        raise KeyError(pub_id)
    c = _content(org, pid, p["content_id"])
    v = _version(c["content_id"], p["version"])
    res = _research(c["research_id"])

    def finish(status: str, message: str, **kw: Any) -> Dict[str, Any]:
        store.update("gs_publishes", "publish_id", pub_id, {"status": status, "message": message[:1000], "executed_at": now(), **kw})
        return {"status": status, "message": message}

    if c["approved_version"] != p["version"] or c["status"] not in ("APPROVED", "PUBLISH_FAILED", "PUBLISHED"):
        return finish("cancelled", "Cancelled: this version is no longer the approved one.")
    # re-check against the brand registry as it is now: facts may have changed since approval
    plain = evidence.strip_markers(v["markdown"], (res or {}).get("sources") or [])
    conflicts = [r for r in await asyncio.to_thread(factcheck.check_text, org, project, plain) if r["status"] in ("CONTRADICTED", "OUTDATED")]
    claims = (res or {}).get("blocks", {}).get("brand", {}).get("claims") or []
    ev = evidence.check(v["markdown"], claims=claims, sources=(res or {}).get("sources") or [], own_hosts=own_hosts(project))
    if conflicts or ev["status"] == "fail":
        out = finish("blocked", ("Blocked at publish time: " + (f"{len(conflicts)} statement(s) now conflict with approved brand facts. " if conflicts else "")
                                 + ("Evidence validation fails." if ev["status"] == "fail" else "")).strip())
        store.update("gs_content", "content_id", c["content_id"], {"status": "PUBLISH_FAILED", "updated_at": now()})
        _review(org, pid, c, p["version"], "publish_blocked", c["status"], "PUBLISH_FAILED", "system", out["message"])
        return out
    from app.domain.commercial.execution_addons import execution_billing

    ok, balance = execution_billing.authorize_and_debit(org_id=org, credits=PUBLISH_CREDITS, reference_id=f"gs:{pub_id}",
                                                        note=f"Publish {c['title'][:60]}", patch_count=1)
    if not ok:
        out = finish("failed", f"Publishing needs {PUBLISH_CREDITS} execution credits (balance {balance}).")
        store.update("gs_content", "content_id", c["content_id"], {"status": "PUBLISH_FAILED", "updated_at": now()})
        _review(org, pid, c, p["version"], "publish_failed", c["status"], "PUBLISH_FAILED", "system", out["message"])
        return out
    try:
        integ, conn = _integration(org, p["integration_id"])
        result = await publishers.publish(integ, conn, _publish_request(c, v, res, pub_id))
    except KeyError:
        result = {"status": "failed", "message": "The integration no longer exists.", "rollback_supported": False}
    except Exception as exc:  # noqa: BLE001 - recorded and refunded below, never left "running"
        logger.warning("Publish %s failed", pub_id, exc_info=True)
        result = {"status": "failed", "message": f"Publishing failed ({type(exc).__name__}).", "rollback_supported": False}
    if result["status"] == "failed":
        execution_billing.refund(org_id=org, credits=PUBLISH_CREDITS, reference_id=f"gs:{pub_id}", reason=result["message"][:200])
        out = finish("failed", result["message"], result_json=j(result))
        store.update("gs_content", "content_id", c["content_id"], {"status": "PUBLISH_FAILED", "updated_at": now()})
        _review(org, pid, c, p["version"], "publish_failed", c["status"], "PUBLISH_FAILED", actor, result["message"])
        store.audit(org, pid, actor, "content.publish_failed", c["content_id"], {"publish_id": pub_id, "message": result["message"]})
        return out
    ver = await verify(result.get("url"), plain) if result["status"] in ("live", "submitted") else {"status": "not_live", "detail": result["message"]}
    finish(result["status"], result["message"], published_url=result.get("url"), target_resource=result.get("resource"),
           rollback_supported=1 if result.get("rollback_supported") else 0, result_json=j(result), verification_json=j(ver), credits_charged=PUBLISH_CREDITS)
    to = "PUBLISHED" if result["status"] in ("live", "submitted") else "APPROVED"
    upd: Dict[str, Any] = {"status": to, "updated_at": now(), "integration_id": p["integration_id"]}
    if to == "PUBLISHED":
        upd.update({"published_version": p["version"], "published_url": result.get("url"), "published_at": now()})
    store.update("gs_content", "content_id", c["content_id"], upd)
    _review(org, pid, c, p["version"], "published" if to == "PUBLISHED" else "publish_pending", c["status"], to, actor, result["message"],
            {"publish_id": pub_id, "verification": ver})
    store.audit(org, pid, actor, "content.published", c["content_id"], {"publish_id": pub_id, "status": result["status"], "url": result.get("url"),
                                                                        "verification": ver.get("status")})
    return {"status": result["status"], "message": result["message"], "verification": ver}


async def verify(url: Optional[str], plain_markdown: str) -> Dict[str, Any]:
    """Is the published page reachable and does it carry this content?"""
    from app.readiness.extract import extract
    from app.readiness.service import fetch_page

    if not url or not url.startswith("http"):
        return {"status": "not_checked", "detail": "No public URL to check."}
    st, final, body, _h, _c, err = await fetch_page(url)
    if err or not st or st >= 400:
        return {"status": "unreachable", "detail": err or f"HTTP {st}", "checked_at": now()}
    page = re.sub(r"\s+", " ", extract(body, final).get("main_text", "")).lower()
    paras = [re.sub(r"\s+", " ", re.sub(r"[#*_>`\[\]()|]", " ", p)).strip().lower() for p in re.split(r"\n\s*\n", plain_markdown)]
    probes = [p[:80] for p in paras if len(p) >= 60][:5]
    hits = sum(1 for p in probes if p[:60] in page)
    ok = probes and hits >= max(1, len(probes) // 2)
    return {"status": "verified" if ok else "content_not_found", "checked_at": now(), "http_status": st, "final_url": final,
            "detail": f"{hits} of {len(probes)} sample passages found on the page"}


async def reverify(org: str, project: Dict[str, Any], pub_id: str, actor: str) -> Dict[str, Any]:
    p = store.one("SELECT * FROM gs_publishes WHERE publish_id=? AND org_id=? AND project_id=?", (pub_id, org, project["project_id"]))
    if not p:
        raise KeyError(pub_id)
    c = _content(org, project["project_id"], p["content_id"])
    res = _research(c["research_id"])
    ver = await verify(p["published_url"], evidence.strip_markers(_version(c["content_id"], p["version"])["markdown"], (res or {}).get("sources") or []))
    upd: Dict[str, Any] = {"verification_json": j(ver)}
    if p["status"] in ("pending_merge", "draft_created") and ver["status"] == "verified":
        upd["status"] = "live"
        store.update("gs_content", "content_id", c["content_id"], {"status": "PUBLISHED", "published_version": p["version"], "published_url": p["published_url"],
                                                                   "published_at": now(), "updated_at": now()})
    store.update("gs_publishes", "publish_id", pub_id, upd)
    store.audit(org, project["project_id"], actor, "content.publish_verified", c["content_id"], {"publish_id": pub_id, "status": ver["status"]})
    return ver


async def rollback(org: str, project: Dict[str, Any], pub_id: str, actor: str) -> Dict[str, Any]:
    from app.geo_studio import publishers

    pid = project["project_id"]
    p = store.one("SELECT * FROM gs_publishes WHERE publish_id=? AND org_id=? AND project_id=?", (pub_id, org, pid), ("result_json",))
    if not p:
        raise KeyError(pub_id)
    if p["status"] not in ("live", "submitted", "draft_created", "pending_merge") or not p["rollback_supported"]:
        raise Invalid("This publication cannot be rolled back.")
    integ, conn = _integration(org, p["integration_id"])
    try:
        msg = await publishers.rollback(integ, conn, (p.get("result") or {}).get("previous") or {})
    except publishers.PublishError as exc:
        raise Invalid(f"Rollback failed: {exc}")
    store.update("gs_publishes", "publish_id", pub_id, {"status": "rolled_back", "rolled_back_at": now(), "rolled_back_by": actor, "message": msg})
    c = _content(org, pid, p["content_id"])
    if c["published_version"] == p["version"]:
        store.update("gs_content", "content_id", c["content_id"], {"status": "APPROVED" if c["approved_version"] == c["current_version"] else "DRAFT",
                                                                   "published_version": None, "published_url": None, "updated_at": now()})
        _review(org, pid, c, p["version"], "rolled_back", c["status"], "APPROVED", actor, msg, {"publish_id": pub_id})
    store.audit(org, pid, actor, "content.rolled_back", c["content_id"], {"publish_id": pub_id})
    return {"message": msg}


def cancel_scheduled(org: str, pid: str, pub_id: str, actor: str) -> None:
    if not store.update("gs_publishes", "publish_id", pub_id, {"status": "cancelled", "message": f"Cancelled by {actor}."},
                        "org_id=? AND project_id=? AND status='scheduled'", (org, pid)):
        raise Invalid("Only a scheduled publication can be cancelled.")
    store.audit(org, pid, actor, "content.publish_cancelled", None, {"publish_id": pub_id})


async def run_due_publishes() -> int:
    from app.workspace.store import get_registry

    due = store.select("SELECT * FROM gs_publishes WHERE status='scheduled' AND scheduled_for <= ?", (now(),))
    n = 0
    for p in due:
        if not store.update("gs_publishes", "publish_id", p["publish_id"], {"status": "running"}, "status='scheduled'"):
            continue  # another worker took it
        try:
            project = get_registry().get_project(p["org_id"], p["project_id"])
            await execute_publish(p["org_id"], project, p["publish_id"], f"schedule:{p['created_by']}")
            n += 1
        except Exception as exc:  # noqa: BLE001
            store.update("gs_publishes", "publish_id", p["publish_id"], {"status": "failed", "message": f"{exc.__class__.__name__}: {str(exc)[:300]}"})
    return n


# ------------------------------------------------------------------------------ performance
def performance(org: str, project: Dict[str, Any], cid: str) -> Dict[str, Any]:
    """Before/after the publication: rankings, AI citations, prompt visibility, AI referrals, conversions, revenue."""
    from urllib.parse import urlsplit

    from app.readiness import service as rs
    from app.readiness.service import url_key

    pid = project["project_id"]
    c = _content(org, pid, cid)
    if not c["published_at"] or not c["published_url"]:
        return {"status": "not_published", "reason": "Performance is measured after the piece is published."}
    pub = datetime.fromisoformat(c["published_at"])
    nowdt = datetime.now(timezone.utc)
    days_after = max(1, (nowdt - pub).days)
    win = min(90, max(days_after, 7))
    before_start = pub - timedelta(days=win)
    ukey = url_key(c["published_url"]).split("?")[0]
    path = urlsplit(c["published_url"]).path or "/"
    out: Dict[str, Any] = {"status": "measured", "published_at": c["published_at"], "url": c["published_url"], "window_days": win, "days_since": days_after,
                           "note": "Before and after compare equal windows around publication. Changes are associations, not proof the content caused them.",
                           "metrics": {}}

    def phase(ts: str) -> Optional[str]:
        try:
            t = datetime.fromisoformat(ts)
        except (TypeError, ValueError):
            return None
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return "before" if before_start <= t < pub else ("after" if pub <= t <= nowdt else None)

    # organic rankings
    if c["target_keyword"]:
        rows = store.select("SELECT checked_at, position, url FROM project_rank_checks WHERE org_id=? AND project_id=? AND lower(keyword)=lower(?) AND checked_at>=?",
                            (org, pid, c["target_keyword"], now(before_start))) if _has_table("project_rank_checks") else []
        agg: Dict[str, List[int]] = {"before": [], "after": []}
        url_rank = []
        for r in rows:
            ph = phase(r["checked_at"])
            if ph and r["position"] is not None:
                agg[ph].append(r["position"])
            if r["url"] and url_key(r["url"]).split("?")[0] == ukey:
                url_rank.append({"checked_at": r["checked_at"], "position": r["position"]})
        out["metrics"]["rankings"] = ({"status": "measured", "keyword": c["target_keyword"],
                                       "avg_position_before": _avg(agg["before"]), "avg_position_after": _avg(agg["after"]), "published_url_positions": url_rank[-10:]}
                                      if rows else {"status": "not_measured", "reason": "The target keyword is not rank-tracked."})
    else:
        out["metrics"]["rankings"] = {"status": "not_measured", "reason": "No target keyword."}

    # AI citations of the page and visibility on the target prompt
    runs = rs._runs(org, pid, since_days=win * 2 + 2)  # noqa: SLF001
    cites = {"before": 0, "after": 0}
    engines: Dict[str, int] = {}
    for r in runs:
        ph = phase(r["observed_at"])
        if ph and any(url_key(u).split("?")[0] == ukey for u in r["cited_urls"]):
            cites[ph] += 1
            if ph == "after":
                engines[r["engine_name"] or r["engine_id"]] = engines.get(r["engine_name"] or r["engine_id"], 0) + 1
    out["metrics"]["ai_citations"] = ({"status": "measured", "before": cites["before"], "after": cites["after"], "engines_after": engines,
                                       "runs_considered": len(runs)} if runs else {"status": "not_measured", "reason": "No tracked AI answers in this period."})
    if c["target_prompt"]:
        pr = [r for r in runs if (r.get("prompt_text") or "").strip().lower() == c["target_prompt"].strip().lower()]
        vis = {"before": [0, 0], "after": [0, 0]}
        for r in pr:
            ph = phase(r["observed_at"])
            if ph:
                vis[ph][1] += 1
                vis[ph][0] += 1 if any(rs._is_own(project, u) for u in r["cited_urls"]) else 0  # noqa: SLF001
        out["metrics"]["prompt_visibility"] = ({"status": "measured", "prompt": c["target_prompt"],
                                                "cited_rate_before": _rate(*vis["before"]), "cited_rate_after": _rate(*vis["after"]),
                                                "answers_before": vis["before"][1], "answers_after": vis["after"][1]}
                                               if pr else {"status": "not_measured", "reason": "The target prompt has no tracked answers."})
    else:
        out["metrics"]["prompt_visibility"] = {"status": "not_measured", "reason": "No target prompt."}

    # AI referral traffic, conversions and revenue landing on the page
    out["metrics"].update(_traffic(org, project, path, before_start, pub, nowdt))
    out["next_actions"] = _next_actions(c, out["metrics"])
    return out


def _has_table(name: str) -> bool:
    return bool(store.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))


def _avg(xs: List[int]) -> Optional[float]:
    return round(sum(xs) / len(xs), 1) if xs else None


def _rate(a: int, n: int) -> Optional[float]:
    return round(a / n * 100, 1) if n else None


def _traffic(org: str, project: Dict[str, Any], path: str, start: datetime, pub: datetime, end: datetime) -> Dict[str, Any]:
    try:
        from app.db.enterprise_intelligence_schema import connect_enterprise_db

        db = connect_enterprise_db()
    except Exception as exc:  # noqa: BLE001
        reason = f"Analytics store unavailable: {exc.__class__.__name__}"
        return {k: {"status": "not_measured", "reason": reason} for k in ("ai_referrals", "conversions", "revenue")}
    try:
        db.row_factory = __import__("sqlite3").Row
        domain = project["primary_domain"]
        has = db.execute("SELECT COUNT(*) FROM visitor_sessions WHERE org_id=? AND domain=?", (org, domain)).fetchone()[0]
        if not has:
            reason = "No first-party analytics for this domain: install the Dristik site tag (AI Traffic) to measure referrals and conversions."
            return {k: {"status": "not_measured", "reason": reason} for k in ("ai_referrals", "conversions", "revenue")}
        res: Dict[str, Any] = {}
        sess = {}
        for ph, a, b in (("before", start, pub), ("after", pub, end)):
            r = db.execute("SELECT COUNT(*) s, SUM(CASE WHEN ai_platform IS NOT NULL THEN 1 ELSE 0 END) ai FROM visitor_sessions WHERE org_id=? AND domain=? "
                           "AND is_bot_or_internal=0 AND landing_page LIKE ? AND started_at_utc>=? AND started_at_utc<?",
                           (org, domain, f"%{path}%", now(a), now(b))).fetchone()
            cv = db.execute("SELECT COUNT(DISTINCT ce.event_id) n, COALESCE(SUM(ra.attributed_revenue),0) rev FROM conversion_events ce "
                            "JOIN visitor_sessions vs ON vs.session_id=ce.session_id LEFT JOIN revenue_attributions ra ON ra.conversion_event_id=ce.event_id "
                            "AND ra.model_name='last_touch' WHERE ce.org_id=? AND vs.domain=? AND vs.landing_page LIKE ? AND ce.event_ts_utc>=? AND ce.event_ts_utc<?",
                            (org, domain, f"%{path}%", now(a), now(b))).fetchone()
            sess[ph] = {"sessions": int(r["s"] or 0), "ai_sessions": int(r["ai"] or 0), "conversions": int(cv["n"] or 0), "revenue": round(float(cv["rev"] or 0), 2)}
        res["ai_referrals"] = {"status": "measured", "before": sess["before"]["ai_sessions"], "after": sess["after"]["ai_sessions"],
                               "all_sessions_before": sess["before"]["sessions"], "all_sessions_after": sess["after"]["sessions"]}
        res["conversions"] = {"status": "measured", "before": sess["before"]["conversions"], "after": sess["after"]["conversions"],
                              "basis": "Conversions in sessions that landed on this page."}
        res["revenue"] = {"status": "measured", "before": sess["before"]["revenue"], "after": sess["after"]["revenue"],
                          "currency": project.get("reporting_currency") or "USD", "basis": "Last-touch attributed revenue of those conversions."}
        return res
    except Exception as exc:  # noqa: BLE001 - analytics schema differences must not break the report
        reason = f"Analytics query failed: {exc.__class__.__name__}"
        return {k: {"status": "not_measured", "reason": reason} for k in ("ai_referrals", "conversions", "revenue")}
    finally:
        db.close()


def _next_actions(c: Dict[str, Any], m: Dict[str, Any]) -> List[str]:
    acts = []
    pv = m.get("prompt_visibility") or {}
    if pv.get("status") == "measured" and (pv.get("cited_rate_after") or 0) <= (pv.get("cited_rate_before") or 0):
        acts.append("AI engines are not citing you more for the target prompt: re-run research and create a content refresh with the newest cited sources.")
    if (m.get("ai_citations") or {}).get("status") == "measured" and not m["ai_citations"]["after"]:
        acts.append("No tracked AI answer cites the page yet: check Citation Readiness for missing entities, quotable passages and evidence.")
    rk = m.get("rankings") or {}
    if rk.get("status") == "measured" and rk.get("avg_position_after") and rk.get("avg_position_before") and rk["avg_position_after"] > rk["avg_position_before"]:
        acts.append("Average ranking for the target keyword fell after publishing: compare with the previous version and the SEO gate findings.")
    if any((m.get(k) or {}).get("status") == "not_measured" for k in ("ai_referrals", "conversions")):
        acts.append("Install the Dristik site tag to connect this page to AI referral traffic, conversions and revenue.")
    return acts or ["Keep monitoring; re-check after more AI answers and ranking checks are collected."]


def dashboard(org: str, pid: str) -> Dict[str, Any]:
    rows = store.select("SELECT status, COUNT(*) n FROM gs_content WHERE org_id=? AND project_id=? GROUP BY status", (org, pid))
    return {"by_status": {r["status"]: r["n"] for r in rows}, "published": store.select(
        "SELECT content_id, title, format, published_url, published_at FROM gs_content WHERE org_id=? AND project_id=? AND published_at IS NOT NULL "
        "ORDER BY published_at DESC LIMIT 50", (org, pid))}


__all__ = ["create", "run_research", "generate", "save_edit", "run_gates", "transition", "publish", "performance", "lj"]
