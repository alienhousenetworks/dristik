"""Pitch workspace lifecycle: agency mode → create → run permitted analyses → report → expire / purge or convert.

A pitch workspace is a project in the agency's own organisation, linked to a pitch record. That keeps every row
tenant-scoped by the agency's org_id: the prospect never gets an account, only a read-only snapshot report link,
and nothing from other customers can be reached. While a pitch is ACTIVE its project is read-only through the normal
feature routes (see ``guard``); analyses run only through this module, which checks quotas first and records usage.

Statuses: ACTIVE → EXPIRED (after seven days: jobs cancelled, share links revoked, project archived, raw AI answer
text cleared) → PURGED (after the retention period: pitch-created data deleted). ACTIVE or EXPIRED → CONVERTED
(becomes a standard client project; everything not yet purged is kept).
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import anyio.from_thread

from app.agency_pitch import policy, store
from app.agency_pitch.policy import QuotaError
from app.agency_pitch.store import j, new_id, now

logger = logging.getLogger(__name__)
_TASKS: Dict[str, asyncio.Task] = {}
SPAWN = None  # tests replace this to run job coroutines themselves
STALE_JOB = timedelta(hours=3)


class Invalid(Exception):
    pass


# ------------------------------------------------------------------------------ agency settings
def set_mode(org: str, actor: str, mode: str) -> Dict[str, Any]:
    if mode not in ("STANDARD", "AGENCY"):
        raise Invalid("An organisation is STANDARD or AGENCY; PITCH is the type of a prospect workspace.")
    a = policy.agency(org)
    if mode == "STANDARD" and store.one("SELECT 1 x FROM ap_pitches WHERE org_id=? AND status='ACTIVE'", (org,)):
        raise Invalid("Expire or convert the active pitch workspaces before leaving agency mode.")
    _save_agency(org, actor, mode=mode, caps=a["caps"], branding=a["branding"])
    store.event(org, None, actor, "agency.mode", {"mode": mode})
    return policy.agency(org)


def set_caps(org: str, actor: str, caps: Dict[str, Any]) -> Dict[str, Any]:
    try:
        clean = policy.validate_caps(caps)
    except QuotaError as exc:
        raise Invalid(str(exc))
    a = policy.agency(org)
    _save_agency(org, actor, mode=a["mode"], caps=clean, branding=a["branding"])
    store.event(org, None, actor, "agency.caps", clean)
    return policy.agency(org)


BRAND_FIELDS = {"agency_name": 120, "logo_url": 500, "primary_color": 7, "accent_color": 7, "contact_name": 120, "contact_email": 254,
                "contact_phone": 40, "website": 300, "footer_text": 400}


def _hex(v: str) -> bool:
    import re

    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", v or ""))


def clean_branding(b: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in (b or {}).items():
        if k == "hide_platform_branding":
            out[k] = bool(v)
            continue
        if k not in BRAND_FIELDS:
            raise Invalid(f"Unknown branding field: {k}.")
        s = str(v or "").strip()[: BRAND_FIELDS[k]]
        if k in ("primary_color", "accent_color") and s and not _hex(s):
            raise Invalid(f"{k.replace('_', ' ')} must be a hex colour like #0F766E.")
        if k in ("logo_url", "website") and s and not s.startswith("https://"):
            raise Invalid(f"{k.replace('_', ' ')} must be an https:// URL.")
        if k == "contact_email" and s and "@" not in s:
            raise Invalid("Enter a valid contact email.")
        out[k] = s
    return out


def set_branding(org: str, actor: str, branding: Dict[str, Any]) -> Dict[str, Any]:
    a = policy.agency(org)
    _save_agency(org, actor, mode=a["mode"], caps=a["caps"], branding={**(a["branding"] or {}), **clean_branding(branding)})
    store.event(org, None, actor, "agency.branding", {})
    return effective_branding(org)


def effective_branding(org: str) -> Dict[str, Any]:
    """Agency branding, falling back to the organisation's white-label settings, then neutral defaults."""
    try:
        from app.identity.tenancy.white_label import get_persisted_white_label

        wl = get_persisted_white_label(org) or {}
    except Exception:  # noqa: BLE001
        wl = {}
    b = policy.agency(org)["branding"] or {}
    return {"agency_name": b.get("agency_name") or wl.get("brand_name") or "", "logo_url": b.get("logo_url") or wl.get("logo_url") or "",
            "primary_color": b.get("primary_color") or wl.get("primary_color") or "#0F766E", "accent_color": b.get("accent_color") or "#F59E0B",
            "contact_name": b.get("contact_name", ""), "contact_email": b.get("contact_email", ""), "contact_phone": b.get("contact_phone", ""),
            "website": b.get("website", ""), "footer_text": b.get("footer_text", ""), "hide_platform_branding": bool(b.get("hide_platform_branding", True))}


def _save_agency(org: str, actor: str, *, mode: str, caps: Dict[str, Any], branding: Dict[str, Any]) -> None:
    with store.conn() as c:
        c.execute("INSERT INTO ap_agencies (org_id, mode, caps_json, branding_json, updated_by, updated_at) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(org_id) DO UPDATE SET mode=excluded.mode, caps_json=excluded.caps_json, branding_json=excluded.branding_json, "
                  "updated_by=excluded.updated_by, updated_at=excluded.updated_at", (org, mode, j(caps), j(branding), actor, now()))


# ------------------------------------------------------------------------------ pitches
def _pitch(org: str, pitch_id: str) -> Dict[str, Any]:
    p = store.one("SELECT * FROM ap_pitches WHERE org_id=? AND pitch_id=?", (org, pitch_id))
    if not p:
        raise KeyError(pitch_id)
    return p


def pitch_for_project(project_id: str) -> Optional[Dict[str, Any]]:
    return store.one("SELECT pitch_id, org_id, status, capabilities_json FROM ap_pitches WHERE project_id=?", (project_id,))


def workspace_type(org: str, project_id: str) -> str:
    p = store.one("SELECT status FROM ap_pitches WHERE org_id=? AND project_id=?", (org, project_id))
    return "PITCH" if p and p["status"] != "CONVERTED" else "STANDARD"


def get(org: str, pitch_id: str) -> Dict[str, Any]:
    p = _pitch(org, pitch_id)
    p["usage"] = policy.usage(p)
    p["jobs"] = store.select("SELECT * FROM ap_jobs WHERE pitch_id=? ORDER BY created_at DESC", (pitch_id,))
    p["reports"] = [_public_report_row(r) for r in store.select("SELECT * FROM ap_reports WHERE pitch_id=? ORDER BY created_at DESC", (pitch_id,))]
    p["events"] = store.select("SELECT * FROM ap_events WHERE org_id=? AND pitch_id=? ORDER BY at DESC, rowid DESC LIMIT 200", (org, pitch_id))
    p["conversion"] = store.one("SELECT * FROM ap_conversions WHERE pitch_id=?", (pitch_id,))
    p["capability_labels"] = {k: policy.CAPABILITIES[k]["label"] for k in p["capabilities"] if k in policy.CAPABILITIES}
    return p


def _public_report_row(r: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in r.items() if k not in ("token_hash", "token_enc", "sections")}
    out["link_active"] = bool(r.get("token_hash")) and not r.get("revoked_at") and r["expires_at"] > now()
    return out


def list_pitches(org: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ap_pitches WHERE org_id=?", [org]
    if status:
        q += " AND status=?"
        a.append(status)
    rows = store.select(q + " ORDER BY created_at DESC", a)
    for r in rows:
        u = policy.usage(r)
        r["usage_summary"] = {"cost_usd": u["used"]["max_cost_usd"], "pages": u["used"]["crawl_budget"], "reports": u["used"]["max_reports"],
                              "running_jobs": u["used"]["max_concurrent_jobs"]}
        r["days_left"] = max(0, (datetime.fromisoformat(r["expires_at"]) - datetime.now(timezone.utc)).days) if r["status"] == "ACTIVE" else 0
    return rows


def create(org: str, actor: str, data: Dict[str, Any]) -> Dict[str, Any]:
    from app.agency_pitch.engines import known_engines
    from app.workspace.store import RegistryConflict, RegistryLimit, get_registry

    a = policy.agency(org)
    if a["mode"] != "AGENCY":
        raise Invalid("Turn on agency mode for this organisation first (Agency Dashboard → settings).")
    active = store.one("SELECT COUNT(*) n FROM ap_pitches WHERE org_id=? AND status='ACTIVE'", (org,))["n"]
    if active >= a["caps"]["max_active_pitches"]:
        raise Invalid(f"Your agency allows {a['caps']['max_active_pitches']} active pitch workspaces.")
    name = (data.get("prospect_name") or "").strip()
    site = (data.get("website") or "").strip()
    if not name or not site:
        raise Invalid("Enter the prospect's company name and website.")
    caps = [c for c in data.get("capabilities") or [] if c in policy.CAPABILITIES]
    if not caps or len(caps) != len(set(data.get("capabilities") or [])):
        raise Invalid("Choose the analyses this pitch may run (from the supported list).")
    for c in caps:
        missing = [r for r in policy.CAPABILITIES[c].get("requires", []) if r not in caps]
        if missing:
            raise Invalid(f"{policy.CAPABILITIES[c]['label']} needs {', '.join(policy.CAPABILITIES[m]['label'] for m in missing)}.")
    try:
        quotas = policy.validate_quotas(data.get("quotas") or {}, a["caps"])
    except QuotaError as exc:
        raise Invalid(str(exc))
    engines = list(dict.fromkeys(e.strip().lower() for e in data.get("engines") or [] if e))
    known = {e["id"] for e in known_engines()}
    if "ai_visibility" in caps:
        if not engines:
            raise Invalid("Select at least one AI engine for AI Visibility.")
        bad = [e for e in engines if e not in known]
        if bad:
            raise Invalid(f"Unknown AI engine(s): {', '.join(bad)}.")
        if len(engines) > quotas["max_engines"]:
            raise Invalid(f"{len(engines)} engines exceed the limit of {quotas['max_engines']}.")
    prompts = [p.strip() for p in data.get("prompts") or [] if p and p.strip()]
    prompts = list(dict.fromkeys(prompts))
    if "ai_visibility" in caps and not prompts:
        raise Invalid("Add the buyer prompts to test in AI engines.")
    if any(len(p) < 4 or len(p) > 400 for p in prompts):
        raise Invalid("Each prompt must be 4–400 characters.")
    if len(prompts) > quotas["max_prompts"]:
        raise Invalid(f"{len(prompts)} prompts exceed the limit of {quotas['max_prompts']}.")
    competitors = [c.strip() for c in data.get("competitors") or [] if c and c.strip()][:5]
    reg = get_registry()
    try:
        project = reg.create_project(org, primary_domain=site, name=f"Pitch · {name}"[:120], country=(data.get("country") or "US").upper(), actor=actor)
    except RegistryConflict:
        raise Invalid("This organisation already has a project for that website. Use the existing project instead of a pitch, so data is not mixed.")
    except (RegistryLimit, ValueError) as exc:
        raise Invalid(str(exc))
    pid = project["project_id"]
    try:
        reg.set_brand(org, pid, brand_name=name, actor=actor)
        if competitors:
            reg.set_competitors(org, pid, [{"domain": c} for c in competitors], actor=actor)
    except Exception as exc:  # noqa: BLE001 - undo the half-made workspace
        reg.archive_project(org, pid, actor=actor)
        raise Invalid(f"Could not set up the workspace: {exc}")
    pitch_id = new_id("pit")
    ts = now()
    store.insert("ap_pitches", {
        "pitch_id": pitch_id, "org_id": org, "project_id": pid, "prospect_name": name[:120], "website": project["primary_domain"],
        "contact_name": (data.get("contact_name") or "")[:120], "contact_email": (data.get("contact_email") or "")[:254],
        "notes": (data.get("notes") or "")[:2000], "status": "ACTIVE", "capabilities_json": j(caps), "engines_json": j(engines),
        "quotas_json": j(quotas), "prompts_json": j(prompts), "competitors_json": j(competitors), "created_by": actor, "created_at": ts,
        "expires_at": now(datetime.now(timezone.utc) + timedelta(days=policy.DURATION_DAYS)), "updated_at": ts})
    store.event(org, pitch_id, actor, "pitch.created", {"capabilities": caps, "engines": engines, "quotas": quotas, "project_id": pid})
    return get(org, pitch_id)


def update_prompts(org: str, pitch_id: str, actor: str, prompts: List[str], competitors: Optional[List[str]] = None) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    p = _pitch(org, pitch_id)
    if p["status"] != "ACTIVE":
        raise Invalid("Only an active pitch can be changed.")
    prompts = list(dict.fromkeys(x.strip() for x in prompts if x and x.strip()))
    if len(prompts) > p["quotas"]["max_prompts"]:
        raise Invalid(f"{len(prompts)} prompts exceed the limit of {p['quotas']['max_prompts']}.")
    if any(len(x) < 4 or len(x) > 400 for x in prompts):
        raise Invalid("Each prompt must be 4–400 characters.")
    upd: Dict[str, Any] = {"prompts_json": j(prompts), "updated_at": now()}
    if competitors is not None:
        comps = [c.strip() for c in competitors if c and c.strip()][:5]
        get_registry().set_competitors(org, p["project_id"], [{"domain": c} for c in comps], actor=actor)
        upd["competitors_json"] = j(comps)
    store.update("ap_pitches", "pitch_id", pitch_id, upd)
    store.event(org, pitch_id, actor, "pitch.updated", {"prompts": len(prompts)})
    return get(org, pitch_id)


# ------------------------------------------------------------------------------ jobs
JOB_KINDS = {"ai_visibility": ["ai_visibility"], "audit": ["seo_audit", "geo_audit", "website_intelligence"], "ai_readiness": ["ai_readiness"],
             "citation_opportunities": ["citation_opportunities"]}


def runnable(p: Dict[str, Any]) -> List[str]:
    return [k for k, caps in JOB_KINDS.items() if any(c in p["capabilities"] for c in caps)]


def start_job(org: str, pitch_id: str, user: Any, kind: str, *, pages: Optional[int] = None) -> Dict[str, Any]:
    """Check quotas, reserve the estimated usage, and start the job in the background."""
    from app.workspace import run_lease

    lease = run_lease.acquire(f"pitch_start:{pitch_id}")  # quota check and reservation are one step per pitch
    if lease is None:
        raise Invalid("Another analysis is being started in this pitch workspace; try again in a moment.")
    try:
        job_id = _reserve_job(org, pitch_id, user, kind, pages)
    finally:
        lease.release()
    _start(job_id, user)
    return store.one("SELECT * FROM ap_jobs WHERE job_id=?", (job_id,)) or {}


def _start(job_id: str, user: Any) -> None:
    from app.agency_pitch import runner

    if SPAWN is not None:
        SPAWN(runner.run(job_id, user))
        return

    def spawn() -> None:
        task = asyncio.get_running_loop().create_task(runner.run(job_id, user))
        _TASKS[job_id] = task
        task.add_done_callback(lambda _t: _TASKS.pop(job_id, None))

    try:
        asyncio.get_running_loop()
    except RuntimeError:  # the route is synchronous, so it runs in a worker thread without a loop
        anyio.from_thread.run_sync(spawn)
    else:
        spawn()


def _reserve_job(org: str, pitch_id: str, user: Any, kind: str, pages: Optional[int]) -> str:
    from app.agency_pitch import runner

    p = _pitch(org, pitch_id)
    if kind not in JOB_KINDS:
        raise Invalid("Unknown analysis.")
    if kind not in runnable(p):
        raise Invalid("This analysis is not permitted in this pitch workspace.")
    if store.one("SELECT 1 x FROM ap_jobs WHERE pitch_id=? AND capability=? AND status IN ('queued','running')", (pitch_id, kind)):
        raise Invalid("This analysis is already running.")
    try:
        plan = runner.plan(p, kind, pages)
    except ValueError as exc:
        raise Invalid(str(exc))
    try:
        cost = policy.check(p, prompts=plan.get("prompts", 0), answers=plan.get("answers", 0), pages=plan.get("pages", 0))
    except QuotaError as exc:
        store.event(org, pitch_id, getattr(user, "email", "user"), "quota.blocked", {"kind": kind, "reason": str(exc)})
        raise Invalid(str(exc))
    job_id = new_id("job")
    actor = getattr(user, "email", None) or getattr(user, "user_id", "user")
    store.insert("ap_jobs", {"job_id": job_id, "pitch_id": pitch_id, "org_id": org, "capability": kind, "status": "queued", "params_json": j(plan),
                             "est_cost_usd": cost, "pages": plan.get("pages", 0), "created_by": actor, "created_at": now()})
    # settled when the job ends
    policy.record(p, "pages", plan.get("pages", 0), plan.get("pages", 0) * policy.cost_per_page(), job_id)
    policy.record(p, "ai_answers", plan.get("answers", 0), plan.get("answers", 0) * policy.cost_per_answer(), job_id)
    store.event(org, pitch_id, actor, "job.started", {"job_id": job_id, "kind": kind, "plan": plan, "est_cost_usd": cost})
    return job_id


def settle(job: Dict[str, Any], *, pages: int, answers: int) -> None:
    """Replace the reservation with what was actually used."""
    with store.conn() as c:
        c.execute("DELETE FROM ap_usage WHERE job_id=?", (job["job_id"],))
    p = store.one("SELECT * FROM ap_pitches WHERE pitch_id=?", (job["pitch_id"],))
    if not p:
        return
    policy.record(p, "pages", pages, pages * policy.cost_per_page(), job["job_id"])
    policy.record(p, "ai_answers", answers, answers * policy.cost_per_answer(), job["job_id"])


def cancel_job(org: str, pitch_id: str, job_id: str, actor: str) -> None:
    j_ = store.one("SELECT * FROM ap_jobs WHERE job_id=? AND pitch_id=? AND org_id=?", (job_id, pitch_id, org))
    if not j_ or j_["status"] not in ("queued", "running"):
        raise Invalid("Only a running analysis can be cancelled.")
    t = _TASKS.get(job_id)
    if t:
        t.cancel()
    store.update("ap_jobs", "job_id", job_id, {"status": "cancelled", "error": f"Cancelled by {actor}.", "finished_at": now()})
    store.event(org, pitch_id, actor, "job.cancelled", {"job_id": job_id})


# ------------------------------------------------------------------------------ expiry, retention, conversion
def expire(pitch: Dict[str, Any], actor: str = "system", reason: str = "seven-day period ended") -> None:
    from app.workspace.store import get_registry

    org, pid = pitch["org_id"], pitch["pitch_id"]
    if not store.update("ap_pitches", "pitch_id", pid, {"status": "EXPIRED", "expired_at": now(), "updated_at": now(),
                                                        "purge_after": now(datetime.now(timezone.utc) + timedelta(days=int(pitch["quotas"]["retention_days"])))},
                        "status='ACTIVE'"):
        return
    for job in store.select("SELECT job_id FROM ap_jobs WHERE pitch_id=? AND status IN ('queued','running')", (pid,)):
        t = _TASKS.get(job["job_id"])
        if t:
            t.cancel()
        store.update("ap_jobs", "job_id", job["job_id"], {"status": "cancelled", "error": "The pitch workspace expired.", "finished_at": now()})
    revoked = 0
    for r in store.select("SELECT report_id FROM ap_reports WHERE pitch_id=? AND revoked_at IS NULL", (pid,)):
        revoked += store.update("ap_reports", "report_id", r["report_id"], {"revoked_at": now(), "revoked_reason": "The pitch workspace expired."})
    cleared = _clear_temporary(pitch)
    try:
        get_registry().archive_project(org, pitch["project_id"], actor=actor)
    except Exception:  # noqa: BLE001 - already archived
        pass
    store.event(org, pid, actor, "pitch.expired", {"reason": reason, "links_revoked": revoked, "temporary_data_cleared": cleared})


def _clear_temporary(pitch: Dict[str, Any]) -> Dict[str, int]:
    """At expiry: drop the raw AI answer text (measurements stay). It is the bulkiest, least necessary data."""
    import sqlite3

    from app.workspace.store import get_registry

    c = db_connect(get_registry().db_path, timeout=20)
    try:
        n = c.execute("UPDATE project_prompt_runs SET raw_content='' WHERE org_id=? AND project_id=? AND raw_content != ''",
                      (pitch["org_id"], pitch["project_id"])).rowcount
        c.commit()
    except sqlite3.OperationalError:
        n = 0
    finally:
        c.close()
    return {"raw_ai_answers": n}


def purge(pitch: Dict[str, Any]) -> Dict[str, int]:
    """After retention: delete what the pitch created. Usage, events and the conversion record are kept as audit history."""
    import sqlite3

    from app.workspace.store import get_registry

    org, proj = pitch["org_id"], pitch["project_id"]
    out: Dict[str, int] = {}
    c = db_connect(get_registry().db_path, timeout=20)
    try:
        for table in ("project_prompt_runs", "project_prompts", "rd_grades", "rd_batches", "rd_assessments", "rd_comparisons", "rd_models", "rd_recs"):
            try:
                out[table] = c.execute(f"DELETE FROM {table} WHERE org_id=? AND project_id=?", (org, proj)).rowcount
            except sqlite3.OperationalError:
                out[table] = 0
        c.commit()
    finally:
        c.close()
    audits = 0
    for aid in pitch.get("analysis_ids") or []:
        try:
            from app.api.routes.audits.analyses import _remove_audit_files
            from app.orchestration.orchestrator import orchestrator

            if orchestrator.repository.delete_run(aid, org):
                audits += 1
            _remove_audit_files(aid)
        except Exception:  # noqa: BLE001
            logger.warning("Could not delete pitch audit %s", aid, exc_info=True)
    out["audits"] = audits
    with store.conn() as db:
        out["reports"] = db.execute("UPDATE ap_reports SET sections_json='[]', token_hash=NULL, token_enc=NULL WHERE pitch_id=?", (pitch["pitch_id"],)).rowcount
    store.update("ap_pitches", "pitch_id", pitch["pitch_id"], {"status": "PURGED", "purged_at": now(), "updated_at": now()}, "status='EXPIRED'")
    store.event(org, pitch["pitch_id"], "system", "pitch.purged", out)
    return out


def expire_now(org: str, pitch_id: str, actor: str) -> Dict[str, Any]:
    p = _pitch(org, pitch_id)
    if p["status"] != "ACTIVE":
        raise Invalid("Only an active pitch can be ended.")
    expire(p, actor, f"ended early by {actor}")
    return get(org, pitch_id)


def convert(org: str, pitch_id: str, actor: str, *, plan: str = "", deal_value: Optional[float] = None, currency: str = "USD",
            notes: str = "", project_name: Optional[str] = None) -> Dict[str, Any]:
    import sqlite3

    from app.workspace.store import get_registry

    p = _pitch(org, pitch_id)
    if p["status"] not in ("ACTIVE", "EXPIRED"):
        raise Invalid({"CONVERTED": "This prospect is already a customer.", "PURGED": "The pitch data was purged after its retention period; "
                       "create a new project instead."}.get(p["status"], "Cannot convert."))
    if deal_value is not None and deal_value < 0:
        raise Invalid("The deal value cannot be negative.")
    reg = get_registry()
    proj = reg.get_project(org, p["project_id"])
    if proj.get("status") == "ARCHIVED":
        try:
            reg.restore_project(org, p["project_id"], actor=actor)
        except Exception as exc:  # noqa: BLE001 - e.g. another active project now uses the domain
            raise Invalid(f"Could not restore the workspace: {exc}")
    reg.update_project(org, p["project_id"], name=(project_name or p["prospect_name"]).strip()[:120], actor=actor)
    c = db_connect(reg.db_path, timeout=20)
    kept: Dict[str, int] = {}
    try:
        for label, table in (("prompts", "project_prompts"), ("ai_answers", "project_prompt_runs"), ("readiness_grades", "rd_grades")):
            try:
                kept[label] = c.execute(f"SELECT COUNT(*) FROM {table} WHERE org_id=? AND project_id=?", (org, p["project_id"])).fetchone()[0]
            except sqlite3.OperationalError:
                kept[label] = 0
    finally:
        c.close()
    kept["audits"] = len(p.get("analysis_ids") or [])
    kept["reports"] = store.one("SELECT COUNT(*) n FROM ap_reports WHERE pitch_id=?", (pitch_id,))["n"]
    store.insert("ap_conversions", {"conversion_id": new_id("cnv"), "pitch_id": pitch_id, "org_id": org, "project_id": p["project_id"],
                                    "converted_by": actor, "plan": plan[:120], "deal_value": deal_value, "currency": (currency or "USD").upper()[:3],
                                    "notes": notes[:2000], "kept_json": j(kept), "at": now()})
    store.update("ap_pitches", "pitch_id", pitch_id, {"status": "CONVERTED", "converted_at": now(), "converted_by": actor, "updated_at": now()})
    store.event(org, pitch_id, actor, "pitch.converted", {"kept": kept, "plan": plan, "deal_value": deal_value, "was": p["status"]})
    return get(org, pitch_id)


def conversions(org: str) -> Dict[str, Any]:
    pitches = store.select("SELECT status, COUNT(*) n FROM ap_pitches WHERE org_id=? GROUP BY status", (org,))
    by = {r["status"]: r["n"] for r in pitches}
    rows = store.select("SELECT c.*, p.prospect_name, p.website, p.created_at pitch_created_at FROM ap_conversions c "
                        "JOIN ap_pitches p ON p.pitch_id=c.pitch_id WHERE c.org_id=? ORDER BY c.at DESC", (org,))
    total = sum(by.values())
    closed = by.get("CONVERTED", 0) + by.get("EXPIRED", 0) + by.get("PURGED", 0)
    values: Dict[str, float] = {}
    for r in rows:
        if r["deal_value"] is not None:
            values[r["currency"]] = round(values.get(r["currency"], 0) + float(r["deal_value"]), 2)
        try:
            r["days_to_convert"] = (datetime.fromisoformat(r["at"]) - datetime.fromisoformat(r["pitch_created_at"])).days
        except (TypeError, ValueError):
            r["days_to_convert"] = None
    return {"by_status": by, "pitches": total, "converted": by.get("CONVERTED", 0),
            "conversion_rate": round(by.get("CONVERTED", 0) / closed * 100, 1) if closed else None, "deal_value": values, "conversions": rows,
            "note": "Conversion rate counts finished pitches only (converted, expired or purged); active pitches are excluded."}


def dashboard(org: str) -> Dict[str, Any]:
    a = policy.agency(org)
    pitches = list_pitches(org)
    active = [p for p in pitches if p["status"] == "ACTIVE"]
    cost = round(sum(p["usage_summary"]["cost_usd"] for p in pitches), 2)
    soon = [p for p in active if p["days_left"] <= 2]
    views = store.one("SELECT COALESCE(SUM(views),0) v FROM ap_reports WHERE org_id=?", (org,))["v"]
    return {"agency": {"mode": a["mode"], "caps": a["caps"]}, "branding": effective_branding(org), "active": len(active),
            "expiring_soon": [{"pitch_id": p["pitch_id"], "prospect_name": p["prospect_name"], "expires_at": p["expires_at"]} for p in soon],
            "running_jobs": sum(p["usage_summary"]["running_jobs"] for p in active), "estimated_cost_usd": cost, "report_views": int(views),
            "conversion": {k: v for k, v in conversions(org).items() if k != "conversions"}, "recent": pitches[:10]}


async def tick() -> Dict[str, int]:
    """Expire due pitches, purge after retention, settle audit jobs, close stale jobs."""
    from app.agency_pitch import runner

    out = {"expired": 0, "purged": 0, "audits_settled": 0, "stale_jobs": 0}
    for p in store.select("SELECT * FROM ap_pitches WHERE status='ACTIVE' AND expires_at <= ?", (now(),)):
        try:
            expire(p)
            out["expired"] += 1
        except Exception:  # noqa: BLE001
            logger.warning("Pitch expiry failed for %s", p["pitch_id"], exc_info=True)
    for p in store.select("SELECT * FROM ap_pitches WHERE status='EXPIRED' AND purge_after <= ?", (now(),)):
        try:
            purge(p)
            out["purged"] += 1
        except Exception:  # noqa: BLE001
            logger.warning("Pitch purge failed for %s", p["pitch_id"], exc_info=True)
    out["audits_settled"] = await asyncio.to_thread(runner.settle_audits)
    cutoff = now(datetime.now(timezone.utc) - STALE_JOB)
    for job in store.select("SELECT job_id, capability FROM ap_jobs WHERE status IN ('queued','running') AND created_at < ?", (cutoff,)):
        if job["job_id"] in _TASKS or job["capability"] == "audit":
            continue
        store.update("ap_jobs", "job_id", job["job_id"], {"status": "failed", "error": "Interrupted (worker restarted).", "finished_at": now()})
        out["stale_jobs"] += 1
    return out
