"""Deployment of a release to the customer's site.

Two kinds of target:

* Pull targets read the published release from Dristik (``GET /api/v1/ai-files/serve/{file}`` with a pull
  key) and cache it for five minutes: the Cloudflare Worker in pull mode, the WordPress must-use plugin and
  customer-hosted servers (nginx or cron). Publishing or rolling back in Dristik changes what they serve on
  the next fetch; nothing has to be redeployed. If Dristik cannot be reached they fall back to the site's own
  file (or the last copy they fetched), never to an empty one.
* Push targets get a copy of the files: Cloudflare Workers KV (through the connected Cloudflare
  integration), a GitHub pull request, and a signed webhook to the customer's own deploy pipeline. A
  rollback pushes the older release again.

Shopify and Webflow cannot be written through their APIs at the site root, so they get the exact content and
steps (``awaiting_manual_upload``) and live validation confirms when the files are in place.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any, Dict, List, Optional, Tuple

import httpx

FILES = {"robots_txt": "robots.txt", "llms_txt": "llms.txt", "llms_full_txt": "llms-full.txt"}
TARGETS: Dict[str, Dict[str, Any]] = {
    "cloudflare_worker": {"label": "Cloudflare Worker", "kind": "pull_or_push",
                          "summary": "A Worker on your zone answers /robots.txt, /llms.txt and /llms-full.txt."},
    "github_pr": {"label": "GitHub pull request", "kind": "push",
                  "summary": "Dristik opens a pull request that writes the files into your repository."},
    "wordpress": {"label": "WordPress", "kind": "pull", "summary": "A must-use plugin serves the published files."},
    "shopify": {"label": "Shopify", "kind": "manual", "summary": "robots.txt.liquid theme template with your policy."},
    "webflow": {"label": "Webflow", "kind": "manual", "summary": "Paste into Site settings → SEO."},
    "customer_hosted": {"label": "Customer-hosted server", "kind": "pull_or_push",
                        "summary": "nginx proxy or a cron job pulls the files; optional signed webhook on every change."},
    "manual": {"label": "Manual upload", "kind": "manual", "summary": "Download the files and upload them to the site root."},
}
PULL_TTL = 300
KV_PREFIX = "dristik:aifiles:"


def managed_files(release: Dict[str, Any]) -> Dict[str, str]:
    return {FILES[k]: release[k] for k in FILES if release.get(k) is not None}


# ------------------------------------------------------------------------------ generated code and steps
def _cloudflare_pull(api: str, files: List[str]) -> Dict[str, Any]:
    mapping = ", ".join(f'"/{f}": "{f}"' for f in files)
    code = f"""// Dristik AI files: serves the release published in Dristik. Set the key with: wrangler secret put AIF_KEY
const API = "{api}";
const FILES = {{ {mapping} }};
const TTL = {PULL_TTL};

export default {{
  async fetch(request, env, ctx) {{
    const url = new URL(request.url);
    const file = FILES[url.pathname];
    if (!file || !["GET", "HEAD"].includes(request.method)) return fetch(request);
    const cache = caches.default;
    const key = new Request(`https://aif.cache/${{url.hostname}}/${{file}}`);
    let res = await cache.match(key);
    if (!res) {{
      try {{
        const r = await fetch(`${{API}}/api/v1/ai-files/serve/${{file}}`, {{
          headers: {{ "x-aif-key": env.AIF_KEY }}, signal: AbortSignal.timeout(3000),
        }});
        if (!r.ok) return fetch(request); // Dristik unreachable or file not managed: your own file is served
        res = new Response(await r.text(), {{ status: 200, headers: {{
          "content-type": "text/plain; charset=utf-8",
          "cache-control": `public, max-age=${{TTL}}`,
          "x-ai-files-release": r.headers.get("x-ai-files-release") || "",
        }} }});
        ctx.waitUntil(cache.put(key, res.clone()));
      }} catch (e) {{
        return fetch(request);
      }}
    }}
    return request.method === "HEAD" ? new Response(null, res) : res;
  }},
}};
"""
    return {"filename": "worker.js", "language": "javascript", "code": code, "steps": [
        "Create a pull key below and copy it (it is shown once).",
        "Create a Worker (wrangler init), paste this script, then run: wrangler secret put AIF_KEY",
        "Add routes for " + ", ".join(f"example.com/{f}" for f in files) + " (only these paths) to the Worker.",
        "Publish a release in Dristik, then run Validate live files.",
    ], "notes": ["Publishing or rolling back in Dristik takes effect within five minutes; nothing has to be redeployed.",
                 "If Dristik cannot be reached, the Worker passes the request to your origin, so your own file is served."]}


def _cloudflare_kv(files: List[str]) -> Dict[str, Any]:
    mapping = ", ".join(f'"/{f}": "{f}"' for f in files)
    code = f"""// Dristik AI files (Workers KV). Bind your Dristik Edge KV namespace as DRISTIK_EDGE_KV.
const FILES = {{ {mapping} }};

export default {{
  async fetch(request, env) {{
    const url = new URL(request.url);
    const file = FILES[url.pathname];
    if (!file || !["GET", "HEAD"].includes(request.method)) return fetch(request);
    const body = await env.DRISTIK_EDGE_KV.get("{KV_PREFIX}" + file);
    if (body === null) return fetch(request);
    const release = (await env.DRISTIK_EDGE_KV.get("{KV_PREFIX}release")) || "";
    return new Response(request.method === "HEAD" ? null : body, {{ headers: {{
      "content-type": "text/plain; charset=utf-8", "cache-control": "public, max-age=300", "x-ai-files-release": release,
    }} }});
  }},
}};
"""
    return {"filename": "worker.js", "language": "javascript", "code": code, "steps": [
        "Connect Cloudflare Edge in Integrations (API token with Workers KV write, account ID and KV namespace ID).",
        "Choose that connection below and save.",
        "Create a Worker with this script, bind the same KV namespace as DRISTIK_EDGE_KV and route the file paths to it.",
        "Publishing writes the files to KV; rollback writes the older release back.",
    ], "notes": ["KV changes can take up to 60 seconds to reach every Cloudflare location."]}


def _wordpress(api: str, files: List[str]) -> Dict[str, Any]:
    extra = [f for f in files if f != "robots.txt"]
    php_map = ", ".join(f"'/{f}' => '{f}'" for f in extra)
    code = f"""<?php
/**
 * Plugin Name: Dristik AI Files
 * Description: Serves the robots.txt, llms.txt and llms-full.txt published in Dristik. Falls back to the last good copy, then to WordPress's own robots.txt.
 */
if (!defined('ABSPATH')) exit;
// In wp-config.php: define('DRISTIK_AIF_KEY', 'aif_...');
const DRISTIK_AIF_API = '{api}';

function dristik_aif_get($file) {{
    $cache_key = 'dristik_aif_' . md5($file);
    $cached = get_transient($cache_key);
    if ($cached !== false) return $cached;
    if (!defined('DRISTIK_AIF_KEY')) return get_option($cache_key . '_last', null);
    $r = wp_remote_get(DRISTIK_AIF_API . '/api/v1/ai-files/serve/' . $file,
        array('timeout' => 3, 'headers' => array('x-aif-key' => DRISTIK_AIF_KEY)));
    if (is_wp_error($r) || wp_remote_retrieve_response_code($r) !== 200) return get_option($cache_key . '_last', null);
    $body = wp_remote_retrieve_body($r);
    set_transient($cache_key, $body, {PULL_TTL});
    update_option($cache_key . '_last', $body, false);
    return $body;
}}
"""
    if "robots.txt" in files:
        code += """
add_filter('robots_txt', function ($output, $public) {
    $b = dristik_aif_get('robots.txt');
    return $b !== null ? $b : $output;
}, 100, 2);
"""
    if extra:
        code += f"""
add_action('parse_request', function () {{
    $path = parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH);
    $map = array({php_map});
    if (!isset($map[$path])) return;
    $b = dristik_aif_get($map[$path]);
    if ($b === null) return;
    header('Content-Type: text/plain; charset=utf-8');
    header('Cache-Control: public, max-age={PULL_TTL}');
    echo $b;
    exit;
}}, 0);
"""
    return {"filename": "dristik-ai-files.php", "language": "php", "code": code, "steps": [
        "Create a pull key below and add define('DRISTIK_AIF_KEY', '<key>'); to wp-config.php.",
        "Upload this file to wp-content/mu-plugins/ (create the folder if it does not exist).",
        "Delete any physical robots.txt / llms.txt in the WordPress root: a real file is served before WordPress runs.",
        "If an SEO plugin edits robots.txt (Yoast, Rank Math), turn that off so the two do not overlap.",
        "Publish a release in Dristik, then run Validate live files.",
    ], "notes": ["Changes in Dristik show within five minutes (transient cache)."]}


def _shopify(release: Dict[str, Any]) -> Dict[str, Any]:
    from app.ai_files.robots_policy import BEGIN, END

    robots = release.get("robots_txt") or ""
    managed = ""
    if BEGIN in robots:
        managed = robots[robots.index(BEGIN): robots.index(END) + len(END)]
    code = (
        "{%- comment -%} Shopify defaults are kept; Dristik's AI crawler policy is appended. {%- endcomment -%}\n"
        "{% for group in robots.default_groups %}\n"
        "  {{- group.user_agent }}\n"
        "  {%- for rule in group.rules -%}\n    {{ rule }}\n  {%- endfor -%}\n"
        "  {%- if group.sitemap != blank %}\n    {{ group.sitemap }}\n  {%- endif %}\n"
        "{% endfor %}\n\n" + managed + "\n")
    return {"filename": "robots.txt.liquid", "language": "liquid", "code": code, "steps": [
        "Online Store → Themes → … → Edit code → Templates → Add a new template → robots.txt.",
        "Replace its content with this template and save. Shopify's default rules stay in place.",
        "Shopify cannot serve /llms.txt or /llms-full.txt at the site root. If the store is behind Cloudflare, "
        "add the Cloudflare Worker target for those two files; otherwise they cannot be published on Shopify.",
        "Run Validate live files to confirm.",
    ], "notes": ["Your other robots.txt rules on Shopify come from the theme defaults, not from the 'other rules' "
                 "box in Dristik."]}


def _webflow() -> Dict[str, Any]:
    return {"filename": None, "language": "text", "code": "", "steps": [
        "Site settings → SEO → Indexing: paste the robots.txt from the preview into the robots.txt box.",
        "If your plan shows an llms.txt upload in Site settings → SEO, upload llms.txt there.",
        "Webflow cannot serve llms-full.txt at the root; use the Cloudflare Worker target if you need it.",
        "Publish the Webflow site, then run Validate live files.",
    ], "notes": []}


def _customer_hosted(api: str, files: List[str]) -> Dict[str, Any]:
    locs = "\n".join(f"""location = /{f} {{
    proxy_pass {api}/api/v1/ai-files/serve/{f};
    proxy_set_header x-aif-key $dristik_aif_key;
    proxy_set_header Host {api.split('://', 1)[-1].split('/')[0]};
    proxy_ssl_server_name on;
    proxy_cache_valid 200 5m;
    proxy_intercept_errors on;
    error_page 404 500 502 503 504 = @origin_{f.replace('.', '_').replace('-', '_')};
}}
location @origin_{f.replace('.', '_').replace('-', '_')} {{ try_files /{f} =404; }}""" for f in files)
    cron = "\n".join(f"""curl -fsS -H "x-aif-key: $AIF_KEY" -D /tmp/{f}.h -o /tmp/{f}.new {api}/api/v1/ai-files/serve/{f} \\
  && echo "$(grep -i '^x-ai-files-sha256:' /tmp/{f}.h | cut -d' ' -f2 | tr -d '\\r')  /tmp/{f}.new" | sha256sum -c --status \\
  && mv /tmp/{f}.new "$WEB_ROOT/{f}\"""" for f in files)
    code = f"""# Option A: nginx (inside the server block). Put the key in an include: set $dristik_aif_key "aif_...";
{locs}

# Option B: cron every 5 minutes (writes the files only when the download is complete and the checksum matches)
#!/bin/sh
set -e
AIF_KEY="aif_..."; WEB_ROOT="/var/www/html"
{cron}
"""
    return {"filename": "dristik-ai-files.conf", "language": "nginx", "code": code, "steps": [
        "Create a pull key below.",
        "Use Option A (nginx proxy, changes show within five minutes) or Option B (cron job that copies the files).",
        "Optional: set a webhook URL to be called on every publish and rollback (signed with HMAC-SHA256).",
        "Run Validate live files to confirm.",
    ], "notes": ["Webhook body: {event, release_id, version_no, files: {name: {sha256, url}}}. "
                 "Header X-Dristik-Signature: sha256=<HMAC of the body with your webhook secret>."]}


def instructions(target: str, api: str, release: Optional[Dict[str, Any]], cfg: Dict[str, Any]) -> Dict[str, Any]:
    if target not in TARGETS:
        raise ValueError(f"Unknown target '{target}'.")
    files = list(managed_files(release).keys()) if release else ["robots.txt", "llms.txt", "llms-full.txt"]
    if target == "cloudflare_worker":
        out = _cloudflare_kv(files) if cfg.get("mode") == "kv" else _cloudflare_pull(api, files)
    elif target == "wordpress":
        out = _wordpress(api, files)
    elif target == "shopify":
        out = _shopify(release or {})
    elif target == "webflow":
        out = _webflow()
    elif target == "customer_hosted":
        out = _customer_hosted(api, files)
    elif target == "github_pr":
        out = {"filename": None, "language": "text", "code": "", "steps": [
            "Connect GitHub in Integrations with access to the site's repository.",
            "Choose that connection, the base branch and where each file lives (for example public/robots.txt).",
            "Publishing opens a pull request; merging it and deploying the site puts the files live.",
            "Rollback opens a new pull request with the earlier release."], "notes": []}
    else:
        out = {"filename": None, "language": "text", "code": "", "steps": [
            "Download each file from the release.", "Upload them to the root of the site (https://example.com/robots.txt …).",
            "Run Validate live files to confirm the right release is live."], "notes": []}
    return {"target": target, **TARGETS[target], **out}


# ------------------------------------------------------------------------------ pushing
async def _github(org: str, cfg: Dict[str, Any], release: Dict[str, Any], action: str,
                  http: Optional[httpx.AsyncClient]) -> Tuple[str, Dict[str, Any]]:
    from app.connectors.github.client import GitHubClient
    from app.connectors.store import connector_store

    iid = cfg.get("integration_id")
    integ = connector_store.get_integration_for_org(iid, org) if iid else None
    if not integ:
        return "failed", {"error": "No GitHub connection is selected, or it belongs to another organisation."}
    creds = connector_store.get_credentials(iid)
    if creds is None:
        return "failed", {"error": "The GitHub connection has no credentials."}
    if not creds.repository and integ.repository:
        creds = creds.model_copy(update={"repository": integ.repository})
    client = GitHubClient(creds)
    repo, token = client.repo, client.token
    if "/" not in (repo or "") or not token:
        return "failed", {"error": "The GitHub connection needs a repository (owner/name) and a token."}
    base = cfg.get("base_branch") or client.default_branch or "main"
    paths = {**{"robots_txt": "robots.txt", "llms_txt": "llms.txt", "llms_full_txt": "llms-full.txt"}, **(cfg.get("paths") or {})}
    api = f"https://api.github.com/repos/{repo}"
    headers = client._headers()
    branch = f"dristik/ai-files-v{release['version_no']}-{release['release_id'][-6:]}"
    own = http is None
    c = http or httpx.AsyncClient(timeout=20)
    try:
        ref = await c.get(f"{api}/git/ref/heads/{base}", headers=headers)
        if ref.status_code != 200:
            return "failed", {"error": f"Could not read branch '{base}' (HTTP {ref.status_code})."}
        sha = ref.json()["object"]["sha"]
        mk = await c.post(f"{api}/git/refs", headers=headers, json={"ref": f"refs/heads/{branch}", "sha": sha})
        if mk.status_code not in (201, 422):
            return "failed", {"error": f"Could not create branch '{branch}' (HTTP {mk.status_code})."}
        written = []
        for key, name in FILES.items():
            body = release.get(key)
            if body is None:
                continue
            path = str(paths.get(key) or name).lstrip("/")
            cur = await c.get(f"{api}/contents/{path}", headers=headers, params={"ref": branch})
            put: Dict[str, Any] = {"message": f"chore(ai-files): {name} from Dristik release v{release['version_no']}",
                                   "branch": branch, "content": base64.b64encode(body.encode()).decode()}
            if cur.status_code == 200:
                existing = cur.json()
                if base64.b64decode(existing.get("content") or "").decode("utf-8", "replace") == body:
                    written.append({"path": path, "changed": False})
                    continue
                put["sha"] = existing.get("sha")
            r = await c.put(f"{api}/contents/{path}", headers=headers, json=put)
            if r.status_code not in (200, 201):
                return "failed", {"error": f"Could not write {path} (HTTP {r.status_code}).", "branch": branch}
            written.append({"path": path, "changed": True})
        if not any(w["changed"] for w in written):
            return "no_change", {"branch": branch, "files": written, "message": "The repository already has these files."}
        title = (f"{'Roll back' if action == 'rollback' else 'Update'} AI crawler files to Dristik release v{release['version_no']}")
        checks = release.get("checks") or {}
        body_md = "\n".join([
            f"Release `{release['release_id']}` (v{release['version_no']}) from Dristik.", "",
            "Files: " + ", ".join(f"`{w['path']}`" for w in written if w["changed"]), "",
            f"robots.txt syntax: {'valid' if (checks.get('robots') or {}).get('valid', True) else 'has errors'}; "
            f"policy conflicts: {len(checks.get('conflicts') or [])}.",
            "", "After merging and deploying, run **Validate live files** in Dristik."])
        pr = await c.post(f"{api}/pulls", headers=headers, json={"title": title, "head": branch, "base": base, "body": body_md})
        if pr.status_code == 422:
            existing = await c.get(f"{api}/pulls", headers=headers, params={"head": f"{repo.split('/')[0]}:{branch}", "state": "open"})
            items = existing.json() if existing.status_code == 200 else []
            if items:
                return "pr_opened", {"branch": branch, "pr_url": items[0].get("html_url"), "pr_number": items[0].get("number"), "files": written}
        if pr.status_code != 201:
            return "failed", {"error": f"Could not open the pull request (HTTP {pr.status_code}).", "branch": branch}
        data = pr.json()
        return "pr_opened", {"branch": branch, "pr_url": data.get("html_url"), "pr_number": data.get("number"), "files": written}
    finally:
        if own:
            await c.aclose()


async def _cloudflare_kv_push(org: str, cfg: Dict[str, Any], release: Dict[str, Any],
                              http: Optional[httpx.AsyncClient]) -> Tuple[str, Dict[str, Any]]:
    from app.connectors.edge_seo.cloudflare_worker import CloudflareEdgeConnector
    from app.connectors.store import connector_store

    iid = cfg.get("integration_id")
    if not iid or not connector_store.get_integration_for_org(iid, org):
        return "failed", {"error": "No Cloudflare Edge connection is selected, or it belongs to another organisation."}
    conn = connector_store.get_connector(iid)
    if not isinstance(conn, CloudflareEdgeConnector) or not (conn.token and conn.account_id and conn.namespace_id):
        return "failed", {"error": "The Cloudflare connection needs an API token, account ID and KV namespace ID."}
    own = http is None
    c = http or httpx.AsyncClient(timeout=20)
    written = []
    try:
        values = {**managed_files(release), "release": release["release_id"]}
        for name, body in values.items():
            r = await c.put(conn._kv_url(KV_PREFIX + name), headers={"Authorization": f"Bearer {conn.token}",
                                                                     "Content-Type": "text/plain"}, content=body.encode())
            if r.status_code != 200:
                return "failed", {"error": f"Cloudflare KV write for {name} returned HTTP {r.status_code}.", "written": written}
            written.append(name)
        return "pushed", {"written": written, "namespace_id": conn.namespace_id}
    finally:
        if own:
            await c.aclose()


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def _webhook(url: str, secret: Optional[str], release: Dict[str, Any], action: str, api: str,
                   http: Optional[httpx.AsyncClient]) -> Tuple[str, Dict[str, Any]]:
    from app.core.security.ssrf import is_safe_url

    ok, why = is_safe_url(url)
    if not ok:
        return "failed", {"error": f"Webhook URL refused: {why}"}
    payload = {"event": "ai_files.rollback" if action == "rollback" else "ai_files.published",
               "release_id": release["release_id"], "version_no": release["version_no"],
               "files": {name: {"sha256": hashlib.sha256(body.encode()).hexdigest(), "url": f"{api}/api/v1/ai-files/serve/{name}"}
                         for name, body in managed_files(release).items()}}
    body = json.dumps(payload, sort_keys=True).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "Dristik-AI-Files/1.0"}
    if secret:
        headers["X-Dristik-Signature"] = sign(secret, body)
    own = http is None
    c = http or httpx.AsyncClient(timeout=10)
    try:
        r = await c.post(url, content=body, headers=headers)
        return ("notified" if 200 <= r.status_code < 300 else "failed"), {"http_status": r.status_code, "event": payload["event"]}
    except httpx.HTTPError as exc:
        return "failed", {"error": f"Webhook call failed: {exc.__class__.__name__}"}
    finally:
        if own:
            await c.aclose()


async def push(target: str, cfg: Dict[str, Any], *, org: str, release: Dict[str, Any], action: str, api: str,
               webhook_secret: Optional[str] = None, http: Optional[httpx.AsyncClient] = None) -> Tuple[str, Dict[str, Any]]:
    """Deliver ``release`` to one target. Returns (status, detail); never raises for a remote failure."""
    try:
        if target == "github_pr":
            return await _github(org, cfg, release, action, http)
        if target == "cloudflare_worker":
            if cfg.get("mode") == "kv":
                return await _cloudflare_kv_push(org, cfg, release, http)
            return "serving_from_dristik", {"message": "The Worker serves this release within five minutes."}
        if target == "wordpress":
            return "serving_from_dristik", {"message": "The WordPress plugin serves this release within five minutes."}
        if target == "customer_hosted":
            if cfg.get("webhook_url"):
                return await _webhook(cfg["webhook_url"], webhook_secret, release, action, api, http)
            return "serving_from_dristik", {"message": "Your server pulls this release on its next fetch."}
        if target in ("shopify", "webflow", "manual"):
            return "awaiting_manual_upload", {"message": "Upload the files as described, then validate."}
        return "failed", {"error": f"Unknown target '{target}'."}
    except httpx.HTTPError as exc:
        return "failed", {"error": f"{TARGETS.get(target, {}).get('label', target)} could not be reached ({exc.__class__.__name__})."}
