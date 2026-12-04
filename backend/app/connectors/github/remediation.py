"""
Dristik AI GitHub Remediation Adapter
Supports surgical single-patch PRs, bundled Monthly Sprint PRs, and verified remote rollbacks.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.connectors.base.models import PatchApplicationResult, RollbackResult
from app.connectors.base.permissions import ConnectorSecurityGuard
from app.connectors.github.client import GitHubClient
from app.domain.enums import ConnectorType, PatchApprovalStatus
from app.domain.models import RemediationPatch
from app.remediation.diff_engine import diff_engine
from app.remediation.rollback import rollback_engine


def _apply_surgical_edit(existing_content: Optional[str], patch: RemediationPatch) -> Tuple[str, str]:
    """
    Replace patch.before_snippet surgically inside existing_content when present.
    Falls back to full after_snippet when creating a new file or when before_snippet is empty.
    Returns (new_content, mode).
    """
    after = patch.after_snippet or ""
    before = (patch.before_snippet or "").strip()
    if existing_content is not None and before and before in existing_content:
        return existing_content.replace(before, after, 1), "surgical_replace"
    return after, "full_write"


class GitHubRemediation:
    execution_mode = "LIVE"

    def __init__(self, client: GitHubClient):
        self.client = client

    async def preview(self, patch: RemediationPatch) -> Dict[str, Any]:
        diff = diff_engine.generate_unified_diff(patch)
        branch_name = f"dristik/fix-{patch.patch_id.lower()}"
        return {
            "platform": "GitHub",
            "repository": self.client.repo,
            "target_branch": self.client.default_branch,
            "proposed_branch": branch_name,
            "target_file": patch.target_file or f"docs/geo/{patch.patch_id.lower()}.md",
            "unified_diff": diff,
            "commit_message": f"fix(dristik): {patch.title} [{patch.finding_id}]",
            "reversible": True,
        }

    async def _commit_patch_to_branch(
        self,
        client: httpx.AsyncClient,
        api: str,
        headers: Dict[str, str],
        branch_name: str,
        patch: RemediationPatch,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        target_file = (patch.target_file or f"docs/geo/{patch.patch_id.lower()}.md").lstrip("/")
        content_url = f"{api}/contents/{target_file}"

        existing_content: Optional[str] = None
        existing_sha: Optional[str] = None
        existing_r = await client.get(content_url, headers=headers, params={"ref": branch_name}, timeout=20.0)
        if existing_r.status_code == 200:
            body = existing_r.json()
            existing_sha = body.get("sha")
            raw_b64 = body.get("content")
            if raw_b64:
                try:
                    existing_content = base64.b64decode(raw_b64).decode("utf-8", errors="replace")
                except Exception:
                    existing_content = None

        new_content, edit_mode = _apply_surgical_edit(existing_content, patch)
        put_body: Dict[str, Any] = {
            "message": f"fix(dristik): {patch.title} [{patch.finding_id}]",
            "branch": branch_name,
            "content": base64.b64encode(new_content.encode("utf-8")).decode("ascii"),
        }
        if existing_sha:
            put_body["sha"] = existing_sha

        put_r = await client.put(content_url, headers=headers, json=put_body, timeout=20.0)
        if put_r.status_code not in (200, 201):
            return False, f"Failed to commit '{target_file}': HTTP {put_r.status_code}", {}

        return True, target_file, {
            "target_file": target_file,
            "edit_mode": edit_mode,
            "had_existing_file": existing_sha is not None,
            "previous_sha": existing_sha,
            "previous_content": existing_content,
        }

    async def apply(
        self,
        patch: RemediationPatch,
        *,
        dry_run: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> PatchApplicationResult:
        ConnectorSecurityGuard.validate_patch_permissions(patch, "github")

        applied_at = datetime.now(timezone.utc).isoformat()
        repo = (self.client.repo or "").strip()
        token = (self.client.token or "").strip()
        target_file = (patch.target_file or f"docs/geo/{patch.patch_id.lower()}.md").lstrip("/")

        if dry_run or not token or "/" not in repo:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.GITHUB,
                applied_at=applied_at,
                target_resource=repo,
                execution_mode="PREVIEW_ONLY",
                diff_summary={"repo": repo, "target_file": target_file},
                pr_url=None,
                pr_number=None,
                message="No pull request was opened (dry_run enabled or missing GitHub token/repo).",
            )

        headers = self.client._headers()
        base_branch = self.client.default_branch or "main"
        branch_name = f"dristik/fix-{patch.patch_id.lower()}"
        api = f"https://api.github.com/repos/{repo}"

        async def _execute(client: httpx.AsyncClient) -> PatchApplicationResult:
            ref_r = await client.get(f"{api}/git/ref/heads/{base_branch}", headers=headers, timeout=20.0)
            if ref_r.status_code != 200:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.GITHUB,
                    applied_at=applied_at, target_resource=repo, execution_mode="LIVE",
                    message=f"Failed to read base branch '{base_branch}': HTTP {ref_r.status_code}",
                )
            base_sha = ref_r.json()["object"]["sha"]

            br_r = await client.post(
                f"{api}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
                timeout=20.0,
            )
            if br_r.status_code not in (200, 201, 422):
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.GITHUB,
                    applied_at=applied_at, target_resource=repo, execution_mode="LIVE",
                    message=f"Failed to create branch '{branch_name}': HTTP {br_r.status_code}",
                )

            ok, file_or_err, commit_meta = await self._commit_patch_to_branch(
                client, api, headers, branch_name, patch
            )
            if not ok:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.GITHUB,
                    applied_at=applied_at, target_resource=repo, execution_mode="LIVE",
                    message=file_or_err,
                )

            pr_r = await client.post(
                f"{api}/pulls",
                headers=headers,
                json={
                    "title": f"[Dristik Fix] {patch.title}",
                    "head": branch_name,
                    "base": base_branch,
                    "body": (
                        f"Automated Dristik remediation for finding `{patch.finding_id}` (`{patch.patch_id}`).\n\n"
                        f"- Target file: `{file_or_err}`\n"
                        f"- Edit mode: `{commit_meta.get('edit_mode')}`\n"
                    ),
                },
                timeout=20.0,
            )
            if pr_r.status_code in (200, 201):
                pr_data = pr_r.json()
                pr_url = pr_data.get("html_url")
                pr_number = pr_data.get("number")
                rollback_engine.capture_pre_patch_snapshot(
                    patch,
                    {
                        "platform": "github",
                        "repository": repo,
                        "base_branch": base_branch,
                        "branch": branch_name,
                        "pr_number": pr_number,
                        "pr_url": pr_url,
                        **commit_meta,
                    },
                )
                patch.approval_status = PatchApprovalStatus.APPLIED
                patch.applied_via = "github"
                patch.pr_url = pr_url
                patch.pr_number = pr_number
                return PatchApplicationResult(
                    success=True,
                    patch_id=patch.patch_id,
                    provider=ConnectorType.GITHUB,
                    applied_at=applied_at,
                    target_resource=f"{repo}:{file_or_err}",
                    execution_mode="LIVE",
                    diff_summary={
                        "repo": repo,
                        "branch": branch_name,
                        "target_file": file_or_err,
                        "edit_mode": commit_meta.get("edit_mode"),
                    },
                    pr_url=pr_url,
                    pr_number=pr_number,
                    message=f"Opened GitHub PR #{pr_number} on {repo}.",
                )
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.GITHUB,
                applied_at=applied_at, target_resource=repo, execution_mode="LIVE",
                message=f"Committed file on '{branch_name}' but PR creation returned HTTP {pr_r.status_code}.",
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.GITHUB,
                applied_at=applied_at, target_resource=repo, execution_mode="LIVE",
                message=f"GitHub PR creation failed: {exc}",
            )

    async def apply_sprint(
        self,
        patches: List[RemediationPatch],
        *,
        sprint_id: str,
        sprint_name: str,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> Dict[str, Any]:
        """Bundle multiple approved patches into a single clean GitHub Pull Request."""
        for p in patches:
            ConnectorSecurityGuard.validate_patch_permissions(p, "github")

        repo = (self.client.repo or "").strip()
        token = (self.client.token or "").strip()
        applied_at = datetime.now(timezone.utc).isoformat()
        if not patches or not token or "/" not in repo:
            return {
                "success": False,
                "sprint_id": sprint_id,
                "provider": "github",
                "execution_mode": "PREVIEW_ONLY",
                "message": "Missing patches, GitHub token, or repository.",
                "committed_patch_ids": [],
                "failed_patches": [],
            }

        headers = self.client._headers()
        base_branch = self.client.default_branch or "main"
        branch_name = f"dristik/sprint-{sprint_id.lower()}"
        api = f"https://api.github.com/repos/{repo}"

        async def _execute(client: httpx.AsyncClient) -> Dict[str, Any]:
            ref_r = await client.get(f"{api}/git/ref/heads/{base_branch}", headers=headers, timeout=20.0)
            if ref_r.status_code != 200:
                return {
                    "success": False,
                    "sprint_id": sprint_id,
                    "provider": "github",
                    "execution_mode": "LIVE",
                    "message": f"Failed to read base branch '{base_branch}': HTTP {ref_r.status_code}",
                    "committed_patch_ids": [],
                    "failed_patches": [],
                }
            base_sha = ref_r.json()["object"]["sha"]
            br_r = await client.post(
                f"{api}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
                timeout=20.0,
            )
            if br_r.status_code not in (200, 201, 422):
                return {
                    "success": False,
                    "sprint_id": sprint_id,
                    "provider": "github",
                    "execution_mode": "LIVE",
                    "message": f"Failed to create sprint branch '{branch_name}': HTTP {br_r.status_code}",
                    "committed_patch_ids": [],
                    "failed_patches": [],
                }

            committed: List[Tuple[RemediationPatch, Dict[str, Any]]] = []
            failed: List[Dict[str, str]] = []
            for p in patches:
                ok, file_or_err, meta = await self._commit_patch_to_branch(
                    client, api, headers, branch_name, p
                )
                if ok:
                    committed.append((p, meta))
                else:
                    failed.append({"patch_id": p.patch_id, "error": file_or_err})

            if not committed:
                return {
                    "success": False,
                    "sprint_id": sprint_id,
                    "provider": "github",
                    "execution_mode": "LIVE",
                    "message": "No sprint patches could be committed to GitHub.",
                    "committed_patch_ids": [],
                    "failed_patches": failed,
                }

            lines = [f"## Dristik Remediation Sprint: {sprint_name} (`{sprint_id}`)", "", "### Included Fixes"]
            for p, meta in committed:
                lines.append(f"- [x] **{p.title}** (`{p.finding_id}`) -> `{meta['target_file']}` ({meta['edit_mode']})")
            if failed:
                lines.extend(["", "### Skipped / Failed"])
                for item in failed:
                    lines.append(f"- [ ] `{item['patch_id']}`: {item['error']}")

            pr_r = await client.post(
                f"{api}/pulls",
                headers=headers,
                json={
                    "title": f"[Dristik Sprint] {sprint_name} ({len(committed)} fixes)",
                    "head": branch_name,
                    "base": base_branch,
                    "body": "\n".join(lines),
                },
                timeout=20.0,
            )
            if pr_r.status_code not in (200, 201):
                return {
                    "success": False,
                    "sprint_id": sprint_id,
                    "provider": "github",
                    "execution_mode": "LIVE",
                    "message": f"Committed {len(committed)} fixes on '{branch_name}' but PR failed: HTTP {pr_r.status_code}",
                    "committed_patch_ids": [p.patch_id for p, _ in committed],
                    "failed_patches": failed,
                }

            pr_data = pr_r.json()
            pr_url = pr_data.get("html_url")
            pr_number = pr_data.get("number")
            for p, meta in committed:
                rollback_engine.capture_pre_patch_snapshot(
                    p,
                    {
                        "platform": "github",
                        "repository": repo,
                        "base_branch": base_branch,
                        "branch": branch_name,
                        "pr_number": pr_number,
                        "pr_url": pr_url,
                        "sprint_id": sprint_id,
                        **meta,
                    },
                )
                p.approval_status = PatchApprovalStatus.APPLIED
                p.applied_via = "github"
                p.pr_url = pr_url
                p.pr_number = pr_number

            return {
                "success": True,
                "sprint_id": sprint_id,
                "provider": "github",
                "execution_mode": "LIVE",
                "applied_at": applied_at,
                "repository": repo,
                "branch": branch_name,
                "pr_url": pr_url,
                "pr_number": pr_number,
                "committed_patch_ids": [p.patch_id for p, _ in committed],
                "failed_patches": failed,
                "message": f"Opened bundled GitHub Sprint PR #{pr_number} with {len(committed)} fixes.",
            }

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            return {
                "success": False,
                "sprint_id": sprint_id,
                "provider": "github",
                "execution_mode": "LIVE",
                "message": f"GitHub sprint PR failed: {exc}",
                "committed_patch_ids": [],
                "failed_patches": [],
            }

    async def rollback(
        self,
        patch: RemediationPatch,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> RollbackResult:
        """Close the Dristik PR and delete its branch on GitHub when a durable snapshot exists."""
        snapshot = rollback_engine.get_latest_snapshot(patch.patch_id)
        state = (snapshot or {}).get("original_state") or {}
        repo = (state.get("repository") or self.client.repo or "").strip()
        branch = state.get("branch") or f"dristik/fix-{patch.patch_id.lower()}"
        pr_number = state.get("pr_number") or patch.pr_number
        token = (self.client.token or "").strip()

        if not token or "/" not in repo or not pr_number:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message="Cannot rollback on GitHub: missing token, repository, or PR number in snapshot.",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )

        headers = self.client._headers()
        api = f"https://api.github.com/repos/{repo}"

        async def _execute(client: httpx.AsyncClient) -> RollbackResult:
            close_r = await client.patch(
                f"{api}/pulls/{pr_number}",
                headers=headers,
                json={"state": "closed"},
                timeout=20.0,
            )
            if close_r.status_code not in (200, 201):
                res = rollback_engine.rollback(
                    patch,
                    remote_confirmed=False,
                    message=f"GitHub refused to close PR #{pr_number}: HTTP {close_r.status_code}",
                )
                return RollbackResult(
                    success=False,
                    patch_id=patch.patch_id,
                    rolled_back_at=res["rolled_back_at"],
                    message=res["message"],
                )

            # Best-effort delete remediation branch (ignore 422 if already deleted).
            await client.delete(f"{api}/git/refs/heads/{branch}", headers=headers, timeout=20.0)
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=True,
                message=f"Closed GitHub PR #{pr_number} and removed branch '{branch}'.",
            )
            return RollbackResult(
                success=True,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"GitHub rollback request failed: {exc}",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )
