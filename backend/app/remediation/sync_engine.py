"""
Developer & CMS Remediation Sync Engine.
Converts Dristik audit findings into:
1. Automated GitHub / GitLab Pull Requests (Next.js / JSON-LD / Meta patches)
2. 1-Click Jira Software / Linear Issue Tickets
"""
import os
from typing import Dict, Any, List, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.security.safe_http import safe_client
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission

router = APIRouter(prefix="/remediation", tags=["Developer Sync Engine"])


class CreatePRRequest(BaseModel):
    repo: str  # e.g. "owner/repo"
    finding_id: str
    target_file: str
    patch_code: str
    branch_name: Optional[str] = None
    pr_title: Optional[str] = None


class CreateIssueRequest(BaseModel):
    project_key: str  # e.g. "ENG" or "SEO"
    finding_id: str
    title: str
    severity: str
    impact_explanation: str
    remediation_advice: str
    suggested_patch: Optional[str] = None
    team_id: Optional[str] = None
    jira_base_url: Optional[str] = None
    jira_email: Optional[str] = None
    jira_api_token: Optional[str] = None
    linear_api_key: Optional[str] = None


class DeveloperSyncEngine:
    """
    Constructs production payloads for GitHub PRs and Jira/Linear issues.
    """

    def generate_github_pr_payload(self, req: CreatePRRequest) -> Dict[str, Any]:
        branch = req.branch_name or f"dristik/fix-{req.finding_id[:8]}"
        title = req.pr_title or f"fix(seo): remediate {req.finding_id} ({req.target_file})"
        body = (
            f"## Dristik AI Autonomous Remediation\n\n"
            f"**Finding ID**: `{req.finding_id}`\n"
            f"**Target File**: `{req.target_file}`\n\n"
            f"### Proposed Code Change:\n"
            f"```tsx\n{req.patch_code}\n```\n\n"
            f"### Acceptance Criteria:\n"
            f"- [ ] Validated structured schema / metadata.\n"
            f"- [ ] Verified Core Web Vitals impact.\n"
            f"- [ ] Triggered Dristik verification re-crawl.\n"
        )
        return {
            "status": "not_submitted",
            "submitted": False,
            "note": "This is a local payload preview. Dristik did not open a pull request.",
            "repo": req.repo,
            "branch": branch,
            "title": title,
            "body": body,
            "files": [{
                "path": req.target_file,
                "content": req.patch_code,
            }],
        }

    def generate_jira_issue_payload(self, req: CreateIssueRequest) -> Dict[str, Any]:
        summary = f"[{req.severity.upper()}] {req.title}"
        priority = "High" if req.severity.lower() in ("critical", "high") else "Medium"
        description = (
            f"*Business Impact*:\n{req.impact_explanation}\n\n"
            f"*Remediation Guidance*:\n{req.remediation_advice}\n\n"
            f"*Suggested Patch*:\n{req.suggested_patch or 'N/A'}"
        )
        if req.jira_base_url:
            # The server's own Jira login must never be sent to an address the caller chose.
            base_url, email, api_token = req.jira_base_url, req.jira_email, req.jira_api_token
        else:
            base_url = os.getenv("JIRA_BASE_URL")
            email = req.jira_email or os.getenv("JIRA_EMAIL")
            api_token = req.jira_api_token or os.getenv("JIRA_API_TOKEN")
        base_url = (base_url or "").strip().rstrip("/")
        email, api_token = (email or "").strip(), (api_token or "").strip()

        if not (base_url and email and api_token):
            return {
                "status": "not_submitted",
                "submitted": False,
                "reason": "credentials_not_configured",
                "note": "This is a local issue preview. Configure JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN to submit live.",
                "issue_key": None,
                "issue_url": None,
                "summary": summary,
                "priority": priority,
                "description": description,
            }

        jira_payload = {
            "fields": {
                "project": {"key": req.project_key},
                "summary": summary,
                "issuetype": {"name": "Task"},
                "priority": {"name": priority},
                "description": {
                    "type": "doc",
                    "version": 1,
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": description}],
                        }
                    ],
                },
            }
        }
        try:
            with safe_client(timeout=15.0) as client:
                resp = client.post(
                    f"{base_url}/rest/api/3/issue",
                    auth=(email, api_token),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    json=jira_payload,
                )
            if resp.status_code in (200, 201):
                data = resp.json()
                issue_key = data.get("key")
                return {
                    "status": "submitted",
                    "submitted": True,
                    "issue_key": issue_key,
                    "issue_url": f"{base_url}/browse/{issue_key}" if issue_key else data.get("self"),
                    "summary": summary,
                    "priority": priority,
                    "description": description,
                }
            return {
                "status": "failed",
                "submitted": False,
                "reason": f"jira_http_{resp.status_code}",
                "note": resp.text[:300],
                "issue_key": None,
                "issue_url": None,
                "summary": summary,
                "priority": priority,
                "description": description,
            }
        except Exception as exc:
            return {
                "status": "failed",
                "submitted": False,
                "reason": f"jira_request_error: {type(exc).__name__}",
                "note": str(exc)[:300],
                "issue_key": None,
                "issue_url": None,
                "summary": summary,
                "priority": priority,
                "description": description,
            }

    def generate_linear_issue_payload(self, req: CreateIssueRequest) -> Dict[str, Any]:
        priority_map = {"critical": 1, "high": 2, "medium": 3, "low": 4}
        priority = priority_map.get(req.severity.lower(), 3)
        description = (
            f"**Business Impact**:\n{req.impact_explanation}\n\n"
            f"**Remediation Guidance**:\n{req.remediation_advice}\n\n"
            f"**Suggested Patch**:\n```tsx\n{req.suggested_patch or 'N/A'}\n```"
        )
        api_key = (req.linear_api_key or os.getenv("LINEAR_API_KEY") or "").strip()
        if not api_key:
            return {
                "status": "not_submitted",
                "submitted": False,
                "reason": "credentials_not_configured",
                "note": "This is a local issue preview. Configure LINEAR_API_KEY to submit live.",
                "issue_id": None,
                "issue_key": None,
                "issue_url": None,
                "title": req.title,
                "priority": priority,
                "description": description,
            }

        team_id = (req.team_id or os.getenv("LINEAR_TEAM_ID") or req.project_key).strip()
        mutation = """
        mutation IssueCreate($input: IssueCreateInput!) {
          issueCreate(input: $input) {
            success
            issue {
              id
              identifier
              url
            }
          }
        }
        """
        variables = {
            "input": {
                "teamId": team_id,
                "title": req.title,
                "description": description,
                "priority": priority,
            }
        }
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    "https://api.linear.app/graphql",
                    headers={
                        "Authorization": api_key,
                        "Content-Type": "application/json",
                    },
                    json={"query": mutation, "variables": variables},
                )
            if resp.status_code == 200:
                body = resp.json()
                created = ((body.get("data") or {}).get("issueCreate")) or {}
                issue = created.get("issue") or {}
                if created.get("success") and issue.get("id"):
                    return {
                        "status": "submitted",
                        "submitted": True,
                        "issue_id": issue.get("id"),
                        "issue_key": issue.get("identifier"),
                        "issue_url": issue.get("url"),
                        "title": req.title,
                        "priority": priority,
                        "description": description,
                    }
                errors = body.get("errors") or []
                err_msg = errors[0].get("message") if errors and isinstance(errors[0], dict) else "Linear issueCreate failed"
                return {
                    "status": "failed",
                    "submitted": False,
                    "reason": "linear_graphql_error",
                    "note": str(err_msg)[:300],
                    "issue_id": None,
                    "issue_key": None,
                    "issue_url": None,
                    "title": req.title,
                    "priority": priority,
                    "description": description,
                }
            return {
                "status": "failed",
                "submitted": False,
                "reason": f"linear_http_{resp.status_code}",
                "note": resp.text[:300],
                "issue_id": None,
                "issue_key": None,
                "issue_url": None,
                "title": req.title,
                "priority": priority,
                "description": description,
            }
        except Exception as exc:
            return {
                "status": "failed",
                "submitted": False,
                "reason": f"linear_request_error: {type(exc).__name__}",
                "note": str(exc)[:300],
                "issue_id": None,
                "issue_key": None,
                "issue_url": None,
                "title": req.title,
                "priority": priority,
                "description": description,
            }


_sync_engine: Optional[DeveloperSyncEngine] = None


def get_developer_sync_engine() -> DeveloperSyncEngine:
    global _sync_engine
    if _sync_engine is None:
        _sync_engine = DeveloperSyncEngine()
    return _sync_engine


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------

@router.post("/github/create-pr")
def create_github_pr_endpoint(
    req: CreatePRRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr"))
):
    engine = get_developer_sync_engine()
    return engine.generate_github_pr_payload(req)


@router.post("/jira/create-issue")
def create_jira_issue_endpoint(
    req: CreateIssueRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr"))
):
    engine = get_developer_sync_engine()
    return engine.generate_jira_issue_payload(req)


@router.post("/linear/create-issue")
def create_linear_issue_endpoint(
    req: CreateIssueRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr"))
):
    engine = get_developer_sync_engine()
    return engine.generate_linear_issue_payload(req)
