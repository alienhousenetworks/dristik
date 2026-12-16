"""
Dristik AI GitHub Verification
Reads the real state of a fix's Pull Request: open, merged (and when), or closed without merging.
A PR that is open is not a deployed fix; one closed without merging never will be.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from app.domain.models import RemediationPatch


class GitHubVerifier:
    def __init__(self, repo: str, client: Any = None):
        self.repo = repo
        self.client = client

    async def pr_state(self, pr_number: Optional[int], *, http_client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
        """{"state": OPEN|MERGED|CLOSED|UNKNOWN, "merged_at": iso|None, "merge_commit_sha": ...}."""
        if not pr_number or not self.repo or self.client is None:
            return {"state": "UNKNOWN", "reason": "No PR number, repository or GitHub credentials."}
        url = f"https://api.github.com/repos/{self.repo}/pulls/{int(pr_number)}"

        async def _get(c: httpx.AsyncClient) -> Dict[str, Any]:
            resp = await c.get(url, headers=self.client._headers(), timeout=15.0)
            if resp.status_code != 200:
                return {"state": "UNKNOWN", "reason": f"GitHub returned HTTP {resp.status_code}."}
            data = resp.json() or {}
            if data.get("merged_at"):
                return {"state": "MERGED", "merged_at": data["merged_at"], "merge_commit_sha": data.get("merge_commit_sha")}
            if data.get("state") == "closed":
                return {"state": "CLOSED", "closed_at": data.get("closed_at")}
            return {"state": "OPEN", "html_url": data.get("html_url")}

        try:
            if http_client is not None:
                return await _get(http_client)
            async with httpx.AsyncClient(timeout=15.0) as c:
                return await _get(c)
        except Exception as exc:
            return {"state": "UNKNOWN", "reason": f"GitHub request failed: {type(exc).__name__}"}

    async def verify_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        pr = await self.pr_state(patch.pr_number)
        return {
            "verified": False,
            "patch_id": patch.patch_id,
            "status": {"MERGED": "MERGED_AWAITING_LIVE_CHECK", "CLOSED": "PR_CLOSED"}.get(pr["state"], "PENDING_VERIFICATION"),
            "pull_request": pr,
            "citation_score_delta": None,
            "notes": f"Pull Request #{patch.pr_number} on {self.repo}: {pr['state']}.",
        }
