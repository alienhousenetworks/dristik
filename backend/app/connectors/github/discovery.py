"""
Dristik AI GitHub repository & framework discovery.

Lists the repository tree with the GitHub API and detects the framework from real
files. Nothing is inferred when the tree cannot be read.
"""
from typing import Any, Dict, List, Optional

import httpx

from app.connectors.github.client import GitHubClient

_FRAMEWORK_RULES = [
    # (framework, marker files, layout candidates)
    ("Next.js App Router", ("next.config.js", "next.config.mjs", "next.config.ts"), ("app/layout.tsx", "app/layout.jsx", "app/layout.js", "src/app/layout.tsx", "src/app/layout.jsx")),
    ("Next.js Pages Router", ("next.config.js", "next.config.mjs", "next.config.ts"), ("pages/_document.tsx", "pages/_document.jsx", "pages/_app.tsx", "src/pages/_document.tsx")),
    ("Astro", ("astro.config.mjs", "astro.config.ts"), ("src/layouts/Layout.astro",)),
    ("Nuxt", ("nuxt.config.ts", "nuxt.config.js"), ("app.vue", "layouts/default.vue")),
    ("Gatsby", ("gatsby-config.js", "gatsby-config.ts"), ("src/components/layout.js", "src/components/layout.tsx")),
    ("Vite", ("vite.config.ts", "vite.config.js"), ("index.html",)),
]


def _empty(repo: str, branch: str, summary: str) -> Dict[str, Any]:
    return {
        "repository": repo,
        "default_branch": branch,
        "detected_framework": None,
        "primary_layout_file": None,
        "robots_file": None,
        "sitemap_file": None,
        "config_file": None,
        "capabilities": [],
        "framework_confidence": None,
        "file_count": None,
        "structure_summary": summary,
    }


def detect(paths: List[str]) -> Dict[str, Optional[str]]:
    files = set(paths)
    for framework, markers, layouts in _FRAMEWORK_RULES:
        config = next((m for m in markers if m in files), None)
        layout = next((l for l in layouts if l in files), None)
        if config and layout:
            return {"framework": framework, "config": config, "layout": layout, "confidence": "HIGH"}
    for framework, markers, layouts in _FRAMEWORK_RULES:
        config = next((m for m in markers if m in files), None)
        if config:
            return {"framework": framework.split(" ")[0], "config": config, "layout": None, "confidence": "MEDIUM"}
    return {"framework": None, "config": None, "layout": None, "confidence": None}


class GitHubDiscovery:
    def __init__(self, client: GitHubClient):
        self.client = client

    async def discover(self) -> Dict[str, Any]:
        repo = self.client.repo
        branch = self.client.default_branch
        if not repo or "/" not in repo:
            return _empty(repo, branch, "Repository is not set. Choose an owner/repo.")
        if not self.client.token:
            return _empty(repo, branch, "Repository uninspected: GitHub token required.")
        url = f"https://api.github.com/repos/{repo}/git/trees/{branch}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(url, headers=self.client._headers(), params={"recursive": "1"})
        except httpx.HTTPError as exc:
            return _empty(repo, branch, f"Repository tree could not be read ({type(exc).__name__}).")
        if resp.status_code != 200:
            return _empty(repo, branch, f"Repository tree could not be read (HTTP {resp.status_code}).")
        body = resp.json()
        paths = [item.get("path", "") for item in body.get("tree") or [] if item.get("type") == "blob"]
        found = detect(paths)
        robots = next((p for p in paths if p.endswith("robots.txt") or p.endswith("robots.ts")), None)
        sitemap = next((p for p in paths if "sitemap" in p.rsplit("/", 1)[-1].lower()), None)
        truncated = bool(body.get("truncated"))
        summary = (
            f"{len(paths)} files listed{' (GitHub truncated the tree)' if truncated else ''}. "
            + (f"Detected {found['framework']} from {found['config']}." if found["framework"] else "No known framework markers found.")
        )
        return {
            "repository": repo,
            "default_branch": branch,
            "detected_framework": found["framework"],
            "primary_layout_file": found["layout"],
            "robots_file": robots,
            "sitemap_file": sitemap,
            "config_file": found["config"],
            "capabilities": ["file_read", "pull_request"] if found["framework"] else ["file_read"],
            "framework_confidence": found["confidence"],
            "file_count": len(paths),
            "structure_summary": summary,
        }
