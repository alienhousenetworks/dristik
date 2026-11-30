"""
Dristik AI GitHub API Client
Manages authentication, repository inspection, branch creation, file commits, and Pull Requests.
"""
import httpx
from typing import Dict, Any, Optional
from app.connectors.base.models import ConnectorCredentials, ConnectorHealth
from app.domain.enums import ConnectorType, ConnectorHealthStatus

class GitHubClient:
    def __init__(self, credentials: ConnectorCredentials):
        self.credentials = credentials
        # No placeholder repository: an unset repository stays unset.
        self.repo = (credentials.repository or "").strip()
        self.installation_id = (credentials.extra or {}).get("installation_id") if getattr(credentials, "extra", None) else None
        self._static_token = credentials.github_token or credentials.access_token or self._oauth_token(credentials.api_key) or ""
        self.default_branch = credentials.branch or "main"

    @property
    def token(self) -> str:
        """Static token (OAuth/PAT) or a fresh GitHub App installation token."""
        if self._static_token:
            return self._static_token
        if self.installation_id:
            from app.connectors.github.app_auth import GitHubAppError, installation_token
            try:
                return installation_token(self.installation_id)
            except GitHubAppError:
                return ""
        return ""

    @staticmethod
    def _oauth_token(raw: Optional[str]) -> str:
        """OAuth connections store the token payload as JSON in api_key."""
        if not raw:
            return ""
        text = str(raw).strip()
        if text.startswith("{"):
            try:
                import json
                return str((json.loads(text) or {}).get("access_token") or "")
            except ValueError:
                return ""
        return text

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Dristik-AI-Connector/3.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    async def test_health(self) -> ConnectorHealth:
        """Pings repository to confirm access token permissions."""
        if not self.repo or "/" not in self.repo:
            return ConnectorHealth(
                provider=ConnectorType.GITHUB,
                status=ConnectorHealthStatus.ERROR,
                authenticated=False,
                message="Repository must be specified in format 'owner/repo'",
            )

        if not self.token:
            return ConnectorHealth(
                provider=ConnectorType.GITHUB,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                message=f"GitHub personal access token is required to access repository '{self.repo}'.",
            )

        try:
            url = f"https://api.github.com/repos/{self.repo}"
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(url, headers=self._headers())
                if resp.status_code == 200:
                    data = resp.json()
                    # Report what GitHub says this token can do on this repository.
                    perms = data.get("permissions") or {}
                    granted = [f"repo:{name}" for name in ("pull", "triage", "push", "maintain", "admin") if perms.get(name)]
                    if data.get("default_branch"):
                        self.default_branch = data["default_branch"]
                    return ConnectorHealth(
                        provider=ConnectorType.GITHUB,
                        status=ConnectorHealthStatus.CONNECTED,
                        authenticated=True,
                        version="GitHub REST API",
                        permissions_granted=granted,
                        message=f"Connected to repository '{data.get('full_name', self.repo)}' ({data.get('default_branch', 'main')})",
                    )
                elif resp.status_code in [401, 403]:
                    return ConnectorHealth(
                        provider=ConnectorType.GITHUB,
                        status=ConnectorHealthStatus.UNAUTHORIZED,
                        authenticated=False,
                        message="Invalid GitHub Personal Access Token or insufficient permissions",
                    )
                else:
                    return ConnectorHealth(
                        provider=ConnectorType.GITHUB,
                        status=ConnectorHealthStatus.ERROR,
                        authenticated=False,
                        message=f"GitHub API returned unexpected status HTTP {resp.status_code}",
                    )
        except Exception as e:
            return ConnectorHealth(
                provider=ConnectorType.GITHUB,
                status=ConnectorHealthStatus.ERROR,
                authenticated=False,
                message=f"Failed to connect to repository '{self.repo}' ({type(e).__name__}).",
            )
