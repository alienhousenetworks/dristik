"""
Dristik AI GitHub Remediation Adapter
Supports surgical single-patch PRs, bundled Monthly Sprint PRs, and verified remote rollbacks.
"""
from __future__ import annotations

import base64
import re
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


_CLEAN_PATH = re.compile(r"^[A-Za-z0-9_.\-/\[\]@()+]+$")


def clean_repo_path(target_file: Optional[str]) -> Optional[str]:
    """A real repository path, or None for a description such as "index.html (<head> section)"."""
    text = (target_file or "").strip().lstrip("/")
    if not text or " " in text or " or " in text or "<" in text or text.endswith("/"):
        return None
    return text if _CLEAN_PATH.match(text) else None


def _apply_surgical_edit(existing_content: Optional[str], patch: RemediationPatch) -> Tuple[Optional[str], str]:
    """
    Replace patch.before_snippet surgically inside existing_content.

    Returns (new_content, mode), or (None, reason) when the edit cannot be made safely. An existing file is
    never overwritten with the snippet, and a new file is only created when the fix says so explicitly.
    """
    after = patch.after_snippet or ""
    before = (patch.before_snippet or "").strip()
    if existing_content is not None:
        if before and before in existing_content:
            if existing_content.count(before) > 1:
                return None, "ambiguous: the text to replace occurs more than once in the file"
            return existing_content.replace(before, after, 1), "surgical_replace"
        return None, "the text this fix replaces is not in the file"
    if (patch.metadata_payload or {}).get("create_file") or not before:
        # A new file (llms.txt, a schema file): the fix replaces nothing, so it adds the file.
        return after, "new_file"
    return None, "the file does not exist in the repository, but the fix expects to replace text in it"


def _search_needle(before: str) -> Optional[str]:
    """The most distinctive line of the replaced text, for GitHub code search."""
    lines = [l.strip() for l in (before or "").splitlines() if len(l.strip()) >= 12]
    lines.sort(key=len, reverse=True)
    for line in lines:
        if '"' not in line:
            return line[:120]
    return lines[0].replace('"', " ")[:120] if lines else None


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
        async def _read(path: str) -> Tuple[Optional[str], Optional[str]]:
            r = await client.get(f"{api}/contents/{path}", headers=headers, params={"ref": branch_name}, timeout=20.0)
            if r.status_code != 200:
                return None, None
            body = r.json()
            try:
                return base64.b64decode(body.get("content") or "").decode("utf-8", errors="replace"), body.get("sha")
            except Exception:
                return None, body.get("sha")

        before = (patch.before_snippet or "").strip()
        target_file = clean_repo_path(patch.target_file)
        existing_content: Optional[str] = None
        existing_sha: Optional[str] = None
        if target_file:
            existing_content, existing_sha = await _read(target_file)

        # The audit sees rendered HTML, not source files: locate the file that actually holds the text.
        if before and (existing_content is None or before not in existing_content):
            needle = _search_needle(before)
            if needle:
                sr = await client.get("https://api.github.com/search/code", headers=headers,
                                      params={"q": f'"{needle}" repo:{self.client.repo}', "per_page": 5}, timeout=20.0)
                candidates = [i.get("path") for i in (sr.json().get("items") or [])] if sr.status_code == 200 else []
                matches = []
                for path in candidates:
                    content, sha = await _read(path)
                    if content is not None and before in content:
                        matches.append((path, content, sha))
                if len(matches) == 1:
                    target_file, existing_content, existing_sha = matches[0]
                elif len(matches) > 1:
                    return False, (f"The text this fix replaces appears in {len(matches)} files "
                                   f"({', '.join(m[0] for m in matches)}); choose the file. Nothing was committed."), {}

        if not target_file:
            return False, ("This fix does not name a file in the repository and its text was not found by code search. "
                           "Nothing was committed."), {}
        content_url = f"{api}/contents/{target_file}"

        new_content, edit_mode = _apply_surgical_edit(existing_content, patch)
        if new_content is None:
            return False, f"Not committed to '{target_file}': {edit_mode}.", {}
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
                # Leave no empty fix branch behind.
                await client.delete(f"{api}/git/refs/heads/{branch_name}", headers=headers, timeout=20.0)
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
