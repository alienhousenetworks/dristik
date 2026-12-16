"""
Dristik AI Closed-Loop Verification Engine
Orchestrates: Detect → Explain → Generate Fix → Approve → Deploy → Verify

A fix counts as live only when the public page serves it. For GitHub that means the PR is merged
*and* the deployed site shows the change. Matching is semantic, not byte-exact: JSON-LD is compared as
data, titles and meta descriptions by their values, and other changes by normalised text, so harmless
formatting by a CMS or build step does not fail a real fix and a stray word does not pass a missing one.
"""
from __future__ import annotations

import html as html_lib
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx  # noqa: F401  (tests patch app.remediation.verifier.httpx)

from app.core.security.safe_http import safe_async_client
from app.domain.enums import PatchOperation, VerificationStatus
from app.domain.models import RemediationPatch, VerificationResult

_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]+>")
_LDJSON = re.compile(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_DESC = re.compile(
    r"<meta\s+[^>]*(?:name=[\"']description[\"'][^>]*content=[\"'](.*?)[\"']|content=[\"'](.*?)[\"'][^>]*name=[\"']description[\"'])",
    re.I | re.S,
)


def _norm(text: str) -> str:
    return _WS.sub(" ", html_lib.unescape(text or "")).strip().lower()


def _visible_text(markup: str) -> str:
    markup = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", markup or "", flags=re.I | re.S)
    return _norm(_TAG.sub(" ", markup))


def _norm_markup(markup: str) -> str:
    s = _norm(markup).replace("'", '"')
    return re.sub(r"\s*(/?>)", r"\1", s)


def _jsonld_objects(raw: str) -> List[Any]:
    out: List[Any] = []
    try:
        data = json.loads(html_lib.unescape(raw.strip()))
    except ValueError:
        return out
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            out.append(item)
            if isinstance(item.get("@graph"), list):
                stack.extend(item["@graph"])
    return out


def _subset(expected: Any, actual: Any) -> bool:
    """Every key/value the fix sets is present in the page's data (extra page fields are fine)."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and _subset(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and all(any(_subset(e, a) for a in actual) for e in expected)
    if isinstance(expected, str) and isinstance(actual, str):
        return _norm(expected) == _norm(actual)
    return expected == actual


def fix_present(page_html: str, patch: RemediationPatch) -> Tuple[bool, str]:
    """(is the fix on the page?, how it was checked)."""
    after = (patch.after_snippet or "").strip()
    if not after:
        return False, "Patch has no expected content to look for."

    # Structured data: compare as data.
    if patch.operation == PatchOperation.UPDATE_JSONLD or "application/ld+json" in after.lower():
        inner = _LDJSON.findall(after) or [after]
        expected = [o for raw in inner for o in _jsonld_objects(raw)]
        if not expected:
            return False, "Patch JSON-LD does not parse."
        page_objs = [o for raw in _LDJSON.findall(page_html) for o in _jsonld_objects(raw)]
        missing = [e.get("@type", "object") for e in expected if not any(_subset(e, p) for p in page_objs)]
        if missing:
            return False, f"Live page structured data lacks: {', '.join(map(str, missing))}."
        return True, f"All {len(expected)} JSON-LD object(s) from the fix are served on the page."

    # Title and meta description: compare values, not markup.
    t = _TITLE.search(after)
    d = _META_DESC.search(after)
    if t or d:
        ok, checks = True, []
        if t:
            live = _TITLE.search(page_html)
            match = bool(live) and _norm(live.group(1)) == _norm(t.group(1))
            ok &= match
            checks.append(f"title {'matches' if match else 'differs'}")
        if d:
            want = d.group(1) or d.group(2) or ""
            live_d = _META_DESC.search(page_html)
            got = (live_d.group(1) or live_d.group(2) or "") if live_d else ""
            match = _norm(got) == _norm(want)
            ok &= match
            checks.append(f"meta description {'matches' if match else 'differs'}")
        return ok, "; ".join(checks)

    title_hint = (patch.title or "").lower()
    if "<" not in after and ("meta description" in title_hint or "title tag" in title_hint or "meta title" in title_hint):
        # A bare value for a title or description field (CMS SEO fields).
        if "description" in title_hint:
            live_d = _META_DESC.search(page_html)
            got = (live_d.group(1) or live_d.group(2) or "") if live_d else ""
            return _norm(got) == _norm(after), "meta description value compared"
        live = _TITLE.search(page_html)
        return bool(live) and _norm(live.group(1)) == _norm(after), "title value compared"

    # Markup in <head> (canonical, robots, hreflang ...): compare normalised tags.
    if patch.operation == PatchOperation.INSERT_HEAD:
        first_tag = re.match(r"\s*(<[^>]+>)", after)
        needle = _norm_markup(first_tag.group(1) if first_tag else after.splitlines()[0])
        return needle in _norm_markup(page_html), "head tag compared after normalising whitespace and quotes"

    # Body changes: the new text is visible, and replaced text is gone.
    after_text = _visible_text(after)
    page_text = _visible_text(page_html)
    if after_text and after_text in page_text:
        before_text = _visible_text(patch.before_snippet or "")
        if before_text and before_text != after_text and before_text in page_text and before_text not in after_text:
            return False, "New text is present but the text it replaces is still on the page."
        return True, "Expected visible text found on the live page."
    if _norm_markup(after) in _norm_markup(page_html):
        return True, "Expected markup found on the live page."
    return False, "Expected change not found on the live page."


class VerificationEngine:
    """Re-fetches the live page and checks the fix is served. Fails closed."""

    def _result(self, patch: RemediationPatch, target: str, status: str, details: str,
                *, resolved: bool = False, live_at: Optional[str] = None) -> VerificationResult:
        return VerificationResult(
            patch_id=patch.patch_id,
            target_url=target or "unknown",
            is_resolved=resolved,
            status=status,
            verified_at=datetime.now(timezone.utc).isoformat(),
            details=details,
            live_at=live_at,
        )

    def _page_url(self, patch: RemediationPatch) -> Optional[str]:
        from app.monitoring.outcome_measurement import _analysis_context, absolute_url

        target = patch.target_url
        if target and target.startswith(("http://", "https://")):
            return target
        analysis_id = str((patch.metadata_payload or {}).get("analysis_id") or "")
        site = (patch.metadata_payload or {}).get("website_url") or _analysis_context(analysis_id).get("website_url")
        return absolute_url(target, site)

    async def _github_state(self, patch: RemediationPatch, deployment: Dict[str, Any]) -> Dict[str, Any]:
        try:
            from app.connectors.store import connector_store

            connector = connector_store.get_connector(str(deployment.get("integration_id") or ""))
            verifier = getattr(connector, "verifier", None)
            if verifier is None or not hasattr(verifier, "pr_state"):
                return {"state": "UNKNOWN", "reason": "GitHub connection is no longer available."}
            return await verifier.pr_state(patch.pr_number or deployment.get("pr_number"))
        except Exception as exc:
            return {"state": "UNKNOWN", "reason": f"GitHub lookup failed: {type(exc).__name__}"}

    async def verify_remediation(self, patch: RemediationPatch, *, deployment: Optional[Dict[str, Any]] = None,
                                 fetch_html: Any = None, pr_state: Optional[Dict[str, Any]] = None) -> VerificationResult:
        deployment = deployment or {}
        live_at: Optional[str] = None
        url = self._page_url(patch)

        if patch.applied_via == "github" or deployment.get("provider") == "github":
            pr = pr_state or await self._github_state(patch, deployment)
            if pr.get("state") == "CLOSED":
                return self._result(patch, url or "", "PR_CLOSED",
                                    f"Pull Request #{patch.pr_number} was closed without merging; the fix never shipped.")
            if pr.get("state") != "MERGED":
                return self._result(patch, url or "", "PENDING_VERIFICATION",
                                    f"Pull Request #{patch.pr_number} is {pr.get('state', 'UNKNOWN').lower()}: "
                                    f"waiting for merge and deploy. {pr.get('reason') or ''}".strip())
            live_at = pr.get("merged_at")

        if not url:
            return self._result(patch, patch.target_url or "", "PENDING_VERIFICATION",
                                "No public page URL is known for this fix, so it cannot be checked on the live site.")
        try:
            if fetch_html is not None:
                status_code, page_html = await fetch_html(url)
            else:
                async with safe_async_client(timeout=15.0, follow_redirects=True) as client:
                    resp = await client.get(url, headers={"User-Agent": "Dristik-Verification-Bot/3.0",
                                                          "Cache-Control": "no-cache", "Pragma": "no-cache"})
                    status_code, page_html = resp.status_code, resp.text
        except Exception as exc:
            return self._result(patch, url, "PENDING_VERIFICATION", f"Live re-check of {url} failed: {type(exc).__name__}.")

        if status_code != 200:
            return self._result(patch, url, "PENDING_VERIFICATION", f"Live page returned HTTP {status_code}.")
        ok, how = fix_present(page_html, patch)
        if ok:
            patch.verification_status = VerificationStatus.VERIFIED
            patch.verification_notes = f"Verified on the live page {url}: {how}"
            return self._result(patch, url, "VERIFIED", f"Fix is live at {url}. {how}", resolved=True,
                                live_at=live_at or datetime.now(timezone.utc).isoformat())
        return self._result(patch, url, "PENDING_VERIFICATION",
                            f"Fix not yet served at {url} (cache or deploy pending). {how}")


verification_engine = VerificationEngine()
