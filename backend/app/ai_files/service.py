"""AI files lifecycle: generate → review → approve → publish (deploy) → validate → monitor → roll back.

Releases are immutable bundles of robots.txt, llms.txt and llms-full.txt (each optional, per project
settings) plus the policy and page selection that produced them. Publishing only moves the project's
``published_release_id`` and pushes to the configured targets; pull targets follow the pointer, so a
rollback is the same operation pointed at an older release.
"""
from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import httpx

from app.agent_pages.service import url_key
from app.ai_files import catalog, deploy, livecheck, llms, robots_policy as rp, store

logger = logging.getLogger(__name__)
FILE_KEYS = livecheck.FILE_KEYS
MANAGE_FLAG = {"robots_txt": "manage_robots", "llms_txt": "manage_llms", "llms_full_txt": "manage_llms_full"}
STATUS_LABELS = {"draft": "Waiting for review", "approved": "Approved, not published", "published": "Published",
                 "superseded": "Replaced by a newer release", "rejected": "Rejected"}


class Conflict(Exception):
    """A state transition that is not allowed (HTTP 409)."""


class Forbidden(Exception):
    """An action this user may not take (HTTP 403)."""


def _site(project: Dict[str, Any]) -> str:
    return f"https://{(project.get('primary_domain') or '').strip().lower()}"


def own_hosts(project: Dict[str, Any]) -> set:
    from app.agent_pages.service import own_hosts as hosts

    return hosts(project)


# ------------------------------------------------------------------------------ inputs
async def fetch_live(project: Dict[str, Any], name: str, fetch: Optional[livecheck.FetchFn] = None) -> Optional[str]:
    """Live file body, or None when it is missing or not a text file. Raises nothing."""
    status, _final, body, headers, _err = await livecheck._safe(fetch or livecheck._default_fetch, f"{_site(project)}/{name}")
    if status != 200 or "html" in (headers.get("content-type") or "").lower():
        return None
    return body


def _crawl(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from app.agent_pages.service import _latest_audit

        aid = _latest_audit(org, project)
        if not aid:
            return {"analysis_id": None, "pages": []}
        from app.orchestration.orchestrator import orchestrator

        return {"analysis_id": aid, "pages": orchestrator.repository.load_crawl_pages(aid)}
    except Exception as exc:  # noqa: BLE001 - no crawl yet: the customer can still add URLs by hand
        logger.info("AI files: no crawl for %s (%s)", project.get("project_id"), exc)
        return {"analysis_id": None, "pages": []}


def _citations(org: str, pid: str) -> Dict[str, int]:
    """Cited URL (url_key without query) -> number of AI answers that cited it."""
    out: Dict[str, int] = {}
    try:
        from app.workspace.prompts import _db

        conn = _db()
        try:
            rows = conn.execute("SELECT cited_urls_json FROM project_prompt_runs WHERE org_id=? AND project_id=? "
                                "ORDER BY observed_at DESC LIMIT 5000", (org, pid)).fetchall()
        finally:
            conn.close()
        for r in rows:
            for u in set(json.loads(r["cited_urls_json"] or "[]")):
                try:
                    k = url_key(u).split("?")[0]
                except (ValueError, TypeError):
                    continue
                out[k] = out.get(k, 0) + 1
    except Exception:  # noqa: BLE001 - citation history is optional
        pass
    return out


def _brand(org: str, pid: str) -> Optional[Dict[str, Any]]:
    try:
        from app.brand_vault.profile import approved_data

        return approved_data(org, pid)
    except Exception:  # noqa: BLE001
        return None


def latest_links(org: str, pid: str) -> List[str]:
    """URLs in the latest release's llms.txt: the sample the permission matrix and conflicts are checked against."""
    rel = store.releases(org, pid, limit=1)
    full = store.get_release(org, pid, rel[0]["release_id"]) if rel else None
    return [r["url"] for r in ((full or {}).get("selection") or {}).get("rows", []) if r.get("included")]


def latest_policy(org: str, pid: str) -> Optional[Dict[str, Any]]:
    rel = store.releases(org, pid, limit=1)
    if not rel:
        return None
    full = store.get_release(org, pid, rel[0]["release_id"])
    return (full or {}).get("policy")


# ------------------------------------------------------------------------------ preview (no save)
def evaluate_policy(policy: Dict[str, Any], *, llms_urls: Sequence[str] = (), sitemap_urls: Sequence[str] = (),
                    label: str = "") -> Dict[str, Any]:
    clean = rp.normalise(policy)
    text = rp.render(clean, label)
    custom = [c["token"] for c in clean["custom_agents"]]
    return {"policy": clean, "robots_txt": text, "syntax": rp.validate_syntax(text),
            "conflicts": rp.conflicts(clean, text, llms_urls=llms_urls, sitemap_urls=sitemap_urls),
            "matrix": rp.matrix(text, list(llms_urls)[:100], custom)}


# ------------------------------------------------------------------------------ generate a release
async def generate(org: str, project: Dict[str, Any], actor: str, *, policy: Optional[Dict[str, Any]] = None,
                   note: Optional[str] = None, fetch: Optional[livecheck.FetchFn] = None,
                   pages: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    st = store.settings(org, pid)
    if not any(st[f] for f in MANAGE_FLAG.values()):
        raise ValueError("Turn on at least one file (robots.txt, llms.txt or llms-full.txt) in settings.")
    live_robots = await fetch_live(project, "robots.txt", fetch)
    if policy is None:
        policy = latest_policy(org, pid) or rp.import_existing(live_robots)
    clean = rp.normalise(policy)
    n = (store.releases(org, pid, limit=1) or [{"version_no": 0}])[0]["version_no"] + 1
    robots_txt = rp.render(clean, f"v{n}") if st["manage_robots"] else None
    effective_robots = robots_txt if robots_txt is not None else (live_robots or "")

    crawl = {"analysis_id": None, "pages": list(pages)} if pages is not None else _crawl(org, project)
    sm = await livecheck.read_sitemaps(_site(project), effective_robots or live_robots, fetch)
    brand = _brand(org, pid)
    search_agents = [c["token"] for c in catalog.CRAWLERS if c["purpose"] == catalog.SEARCH]
    selection = llms.select(crawl["pages"], own_hosts=own_hosts(project), brand=brand, sitemap_lastmod=sm["urls"],
                            citations=_citations(org, pid), overrides=st["overrides"], extra_urls=st["extra_urls"],
                            robots_txt=effective_robots, max_links=int(st["max_links"]), ai_search_agents=search_agents)
    home = next((r for r in selection["rows"] if r["type"] == "home"), None)
    head = llms.header(brand, project, home)
    llms_txt = llms.render_llms(head, selection["rows"]) if st["manage_llms"] else None
    full_txt, full_stats = None, None
    if st["manage_llms_full"]:
        texts = {}
        for p in crawl["pages"]:
            u = getattr(p, "final_url", None) or getattr(p, "url", None) if not isinstance(p, dict) else (p.get("final_url") or p.get("url"))
            body = getattr(p, "body_text", None) if not isinstance(p, dict) else p.get("body_text")
            if u and body:
                texts[u] = body
        full_txt, full_stats = llms.render_llms_full(head, selection["rows"], texts, max_pages=int(st["max_full_pages"]))
    links = [r["url"] for r in selection["rows"] if r.get("included")]
    hosts = own_hosts(project)
    checks: Dict[str, Any] = {
        "robots": rp.validate_syntax(robots_txt) if robots_txt is not None else None,
        "conflicts": rp.conflicts(clean if robots_txt is not None else None, effective_robots, llms_urls=links,
                                  sitemap_urls=["https://" + k for k in list(sm["urls"])[:500]]) if effective_robots else [],
        "llms": llms.validate(llms_txt, hosts) if llms_txt is not None else None,
        "llms_full": llms.validate(full_txt, hosts, full=True) if full_txt is not None else None,
        "llms_full_stats": full_stats,
    }
    checks["blocking"] = _blocking(checks)
    for r in selection["rows"]:
        r.pop("has_text", None)
    source = {"analysis_id": crawl["analysis_id"], "crawled_pages": len(crawl["pages"]), "sitemap_urls": len(sm["urls"]),
              "sitemap_files": sm["files"], "brand_profile_version": head.get("brand_version"), "header_source": head["source"],
              "live_robots_found": live_robots is not None, "signals": selection["signals"],
              "generated_at": datetime.now(timezone.utc).isoformat()}
    base = store.settings(org, pid).get("published_release_id")
    return store.add_release(org, pid, robots_txt=robots_txt, llms_txt=llms_txt, llms_full_txt=full_txt, policy=clean,
                             selection={k: selection[k] for k in ("rows", "included", "excluded")}, checks=checks,
                             source=source, actor=actor, base_release_id=base, note=(note or "")[:500] or None)


def _blocking(checks: Dict[str, Any]) -> List[str]:
    out = []
    if checks.get("robots") and not checks["robots"]["valid"]:
        out.append("robots.txt has syntax errors.")
    if any(c["severity"] == "error" for c in checks.get("conflicts") or []):
        out.append("The crawler policy has a blocking conflict: " +
                   "; ".join(c["message"] for c in checks["conflicts"] if c["severity"] == "error"))
    if checks.get("llms") and not checks["llms"]["valid"]:
        out.append("llms.txt is not valid: " + "; ".join(i["message"] for i in checks["llms"]["issues"] if i["severity"] == "error"))
    if checks.get("llms_full") and not checks["llms_full"]["valid"]:
        out.append("llms-full.txt is not valid.")
    return out


# ------------------------------------------------------------------------------ review
def _release(org: str, pid: str, rid: str) -> Dict[str, Any]:
    r = store.get_release(org, pid, rid)
    if not r:
        raise KeyError(rid)
    return r


def approve(org: str, pid: str, rid: str, actor: str, note: Optional[str] = None, *, acknowledge_conflicts: bool = False) -> Dict[str, Any]:
    r = _release(org, pid, rid)
    if r["status"] != "draft":
        raise Conflict(f"Only a release waiting for review can be approved (this one is {STATUS_LABELS.get(r['status'], r['status'])}).")
    blocking = (r.get("checks") or {}).get("blocking") or []
    if blocking and not acknowledge_conflicts:
        raise Conflict("Fix these first, or approve with the conflicts acknowledged: " + " ".join(blocking))
    if store.settings(org, pid)["require_separate_approver"] and r["created_by"] == actor:
        raise Forbidden("This project requires a different person to approve a release than the one who generated it.")
    return store.update_release(org, pid, rid, status="approved", approved_by=actor, approved_at=store.now(),
                                review_note=(note or "")[:1000] or None)


def reject(org: str, pid: str, rid: str, actor: str, note: Optional[str]) -> Dict[str, Any]:
    r = _release(org, pid, rid)
    if r["status"] not in ("draft", "approved"):
        raise Conflict("Only an unpublished release can be rejected.")
    return store.update_release(org, pid, rid, status="rejected", review_note=f"Rejected by {actor}: {(note or '').strip()}"[:1000])


# ------------------------------------------------------------------------------ publish and roll back
def _webhook_secret(st: Dict[str, Any]) -> Optional[str]:
    enc = (st.get("targets") or {}).get("customer_hosted", {}).get("webhook_secret_enc")
    if not enc:
        return None
    try:
        from app.connectors.crypto_keyring import decrypt

        return decrypt(enc)
    except Exception:  # noqa: BLE001
        return None


async def _deploy(org: str, pid: str, rel: Dict[str, Any], action: str, actor: str, api: str,
                  http: Optional[httpx.AsyncClient]) -> List[Dict[str, Any]]:
    st = store.settings(org, pid)
    out = [store.add_deployment(org, pid, rel["release_id"], action, "dristik", "serving",
                                {"message": "Pull targets and the serve endpoint now return this release."}, actor)]
    for target, cfg in (st.get("targets") or {}).items():
        if not cfg.get("enabled") or target not in deploy.TARGETS:
            continue
        status, detail = await deploy.push(target, cfg, org=org, release=rel, action=action, api=api,
                                           webhook_secret=_webhook_secret(st), http=http)
        out.append(store.add_deployment(org, pid, rel["release_id"], action, target, status, detail, actor))
    return out


async def publish(org: str, pid: str, rid: str, actor: str, *, api: str, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    r = _release(org, pid, rid)
    if r["status"] != "approved":
        raise Conflict("Approve the release before publishing it.")
    store.supersede_published(org, pid, rid)
    rel = store.update_release(org, pid, rid, status="published", published_at=store.now())
    store.save_settings(org, pid, {"published_release_id": rid})
    return {"release": _light(rel), "deployments": await _deploy(org, pid, rel, "publish", actor, api, http)}


async def rollback(org: str, pid: str, rid: str, actor: str, *, api: str, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    r = _release(org, pid, rid)
    st = store.settings(org, pid)
    if st.get("published_release_id") == rid:
        raise Conflict("This release is already published.")
    if not r.get("published_at"):
        raise Conflict("Only a release that was published before can be rolled back to.")
    store.supersede_published(org, pid, rid)
    rel = store.update_release(org, pid, rid, status="published")
    store.save_settings(org, pid, {"published_release_id": rid})
    return {"release": _light(rel), "deployments": await _deploy(org, pid, rel, "rollback", actor, api, http)}


async def redeploy(org: str, pid: str, target: str, actor: str, *, api: str, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    st = store.settings(org, pid)
    rid = st.get("published_release_id")
    if not rid:
        raise Conflict("Nothing is published yet.")
    cfg = (st.get("targets") or {}).get(target)
    if not cfg:
        raise ValueError("That deployment target is not set up.")
    rel = _release(org, pid, rid)
    status, detail = await deploy.push(target, cfg, org=org, release=rel, action="redeploy", api=api,
                                       webhook_secret=_webhook_secret(st), http=http)
    return store.add_deployment(org, pid, rid, "redeploy", target, status, detail, actor)


# ------------------------------------------------------------------------------ validation and monitoring
async def validate(org: str, project: Dict[str, Any], actor: str, *, trigger: str = "manual",
                   fetch: Optional[livecheck.FetchFn] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    st = store.settings(org, pid)
    published = store.get_release(org, pid, st["published_release_id"]) if st.get("published_release_id") else None
    res = await livecheck.validate_live(project, st, published, store.all_hashes(org, pid), fetch=fetch)
    row = store.add_validation(org, pid, expected=(published or {}).get("release_id"), detected=res["detected_release_id"],
                               status=res["status"], drift=res["drift"], trigger=trigger, results=res, actor=actor)
    patch: Dict[str, Any] = {"last_validation_at": row["created_at"], "last_validation_status": res["status"]}
    if res["status"] == "passed" or (res["status"] == "warning" and not res["drift"]):
        patch["last_success_at"] = row["created_at"]
    store.save_settings(org, pid, patch)
    if published and res["drift"]:
        logger.warning("AI files drift for %s/%s: live files do not match release v%s", org, pid, published["version_no"])
    return row


def _hours_since(iso: Optional[str]) -> float:
    if not iso:
        return 1e9
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 3600
    except ValueError:
        return 1e9


async def validate_all_due() -> Dict[str, int]:
    """Scheduler hook: re-validate projects with a published release whose last check is older than their interval."""
    from app.workspace.store import ProjectNotFound, get_registry

    done = failed = 0
    for item in store.projects_with_published():
        st = item["settings"]
        if _hours_since(st.get("last_validation_at")) < max(1, int(st.get("validation_interval_hours") or 24)):
            continue
        try:
            project = get_registry().get_project(item["org_id"], item["project_id"])
            await validate(item["org_id"], project, "system", trigger="scheduled")
            done += 1
        except ProjectNotFound:
            continue
        except Exception as exc:  # noqa: BLE001 - one project must not stop the others
            failed += 1
            logger.warning("AI files validation failed for %s: %s", item["project_id"], exc)
    return {"validated": done, "failed": failed}


# ------------------------------------------------------------------------------ serving and reading
def serve(org: str, pid: str, name: str) -> Optional[Dict[str, Any]]:
    key = {v: k for k, v in FILE_KEYS.items()}.get(name)
    rid = store.settings(org, pid).get("published_release_id")
    if not key or not rid:
        return None
    r = store.get_release(org, pid, rid)
    if not r or r.get(key) is None:
        return None
    return {"body": r[key], "release_id": rid, "version_no": r["version_no"], "sha256": (r.get("hashes") or {}).get(key)}


def _light(r: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in r.items() if k not in ("robots_txt", "llms_txt", "llms_full_txt", "policy", "selection")}


def diff(org: str, pid: str, a: str, b: str) -> Dict[str, Any]:
    ra, rb = _release(org, pid, a), _release(org, pid, b)
    files = {}
    for key, name in FILE_KEYS.items():
        files[name] = rp.diff(ra.get(key) or "", rb.get(key) or "", f"v{ra['version_no']}/{name}", f"v{rb['version_no']}/{name}")
    pa, pb = (ra.get("policy") or {}).get("crawlers") or {}, (rb.get("policy") or {}).get("crawlers") or {}
    policy_changes = [{"token": t, "from": (pa.get(t) or {}).get("mode", "inherit"), "to": (pb.get(t) or {}).get("mode", "inherit")}
                      for t in sorted(set(pa) | set(pb)) if (pa.get(t) or {}) != (pb.get(t) or {})]
    ia = {r["url_key"] for r in (ra.get("selection") or {}).get("rows", []) if r.get("included")}
    ib = {r["url_key"] for r in (rb.get("selection") or {}).get("rows", []) if r.get("included")}
    return {"from": {"release_id": a, "version_no": ra["version_no"]}, "to": {"release_id": b, "version_no": rb["version_no"]},
            "files": files, "policy_changes": policy_changes,
            "pages_added": sorted(ib - ia), "pages_removed": sorted(ia - ib)}


def overview(org: str, pid: str) -> Dict[str, Any]:
    st = store.settings(org, pid)
    rels = store.releases(org, pid, limit=50)
    published = next((r for r in rels if r["release_id"] == st.get("published_release_id")), None)
    vals = store.validations(org, pid, limit=1)
    last = vals[0] if vals else None
    return {
        "settings": public_settings(st),
        "published": published, "latest": rels[0] if rels else None,
        "pending_review": sum(1 for r in rels if r["status"] == "draft"),
        "approved_unpublished": sum(1 for r in rels if r["status"] == "approved"),
        "releases": len(rels),
        "last_validation": None if not last else {k: last[k] for k in ("validation_id", "status", "drift", "created_at",
                                                                         "detected_release_id", "expected_release_id", "trigger")},
        "live_files": None if not last else {k: {kk: v.get(kk) for kk in ("status", "detected", "managed", "url")}
                                             for k, v in (last["results"].get("files") or {}).items()},
        "deployments": store.deployments(org, pid, limit=10),
    }


def public_settings(st: Dict[str, Any]) -> Dict[str, Any]:
    out = json.loads(json.dumps(st))
    ch = (out.get("targets") or {}).get("customer_hosted")
    if ch is not None:
        ch["webhook_secret_set"] = bool(ch.pop("webhook_secret_enc", None))
    return out


def update_settings(org: str, pid: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    st = store.settings(org, pid)
    clean: Dict[str, Any] = {}
    for f in ("manage_robots", "manage_llms", "manage_llms_full", "require_separate_approver"):
        if f in patch and patch[f] is not None:
            clean[f] = bool(patch[f])
    for f, lo, hi in (("max_links", 5, 300), ("max_full_pages", 1, 200), ("validation_interval_hours", 1, 168)):
        if patch.get(f) is not None:
            v = int(patch[f])
            if not lo <= v <= hi:
                raise ValueError(f"{f.replace('_', ' ')} must be between {lo} and {hi}.")
            clean[f] = v
    if patch.get("extra_urls") is not None:
        urls = []
        for u in patch["extra_urls"][:200]:
            u = str(u).strip()
            if not u:
                continue
            if not u.startswith(("http://", "https://")):
                u = "https://" + u
            from urllib.parse import urlsplit

            if (urlsplit(u).hostname or "").lower().removeprefix("www.") not in (patch.get("_own_hosts") or set()):
                raise ValueError(f"{u} is not on one of this project's domains.")
            urls.append(u.split("#")[0])
        clean["extra_urls"] = list(dict.fromkeys(urls))
    if patch.get("overrides") is not None:
        ov: Dict[str, Dict[str, Any]] = {}
        for key, o in dict(patch["overrides"]).items():
            if not isinstance(o, dict):
                continue
            item = {}
            if o.get("include") in (True, False):
                item["include"] = o["include"]
            if o.get("optional") in (True, False):
                item["optional"] = o["optional"]
            for k, lim in (("section", 40), ("title", 120), ("description", 200)):
                if o.get(k):
                    item[k] = str(o[k]).replace("\n", " ").strip()[:lim]
            if item:
                ov[str(key)[:500]] = item
        if len(ov) > 2000:
            raise ValueError("Too many page overrides.")
        clean["overrides"] = ov
    if patch.get("targets") is not None:
        targets = dict(st.get("targets") or {})
        for name, cfg in dict(patch["targets"]).items():
            if name not in deploy.TARGETS:
                raise ValueError(f"Unknown deployment target '{name}'.")
            cfg = dict(cfg or {})
            prev = targets.get(name) or {}
            item: Dict[str, Any] = {"enabled": bool(cfg.get("enabled", prev.get("enabled", False)))}
            if name == "cloudflare_worker":
                item["mode"] = "kv" if cfg.get("mode", prev.get("mode")) == "kv" else "pull"
                item["integration_id"] = cfg.get("integration_id", prev.get("integration_id"))
            if name == "github_pr":
                item["integration_id"] = cfg.get("integration_id", prev.get("integration_id"))
                item["base_branch"] = str(cfg.get("base_branch") or prev.get("base_branch") or "main")[:100]
                paths = {**(prev.get("paths") or {}), **(cfg.get("paths") or {})}
                for k, v in paths.items():
                    if k not in FILE_KEYS or not str(v or "").strip() or ".." in str(v):
                        raise ValueError(f"Invalid repository path for {k}.")
                item["paths"] = {k: str(v).strip().lstrip("/")[:300] for k, v in paths.items()}
            if name == "customer_hosted":
                url = cfg.get("webhook_url", prev.get("webhook_url"))
                if url:
                    from app.core.security.ssrf import is_safe_url

                    ok, why = is_safe_url(str(url))
                    if not ok or not str(url).startswith("https://"):
                        raise ValueError(f"Webhook URL must be a public https URL ({why or 'not https'}).")
                item["webhook_url"] = url or None
                if prev.get("webhook_secret_enc"):
                    item["webhook_secret_enc"] = prev["webhook_secret_enc"]
            targets[name] = item
        clean["targets"] = targets
    return public_settings(store.save_settings(org, pid, clean))


def rotate_webhook_secret(org: str, pid: str) -> str:
    from app.connectors.crypto_keyring import encrypt

    st = store.settings(org, pid)
    targets = dict(st.get("targets") or {})
    ch = dict(targets.get("customer_hosted") or {"enabled": False})
    secret = "whsec_" + secrets.token_urlsafe(32)
    ch["webhook_secret_enc"] = encrypt(secret)
    targets["customer_hosted"] = ch
    store.save_settings(org, pid, {"targets": targets})
    return secret
