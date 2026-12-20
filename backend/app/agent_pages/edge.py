"""Edge delivery scripts for Cloudflare Workers, Fastly (VCL), Vercel Middleware and CloudFront Functions.

All four follow the same rules:

* Only GET/HEAD requests for pages (not assets) whose user agent names a known AI crawler (or that carry a
  verification probe) are considered. Every other request goes straight to the normal site untouched.
* The edge asks Dristik which version, if any, to serve. That answer is never cached, so a publish,
  rollback or withdrawal applies to the next request. Dristik does the bot verification.
* Any error, timeout or "origin" answer falls back to the normal page.
* The response carries ``X-Agent-Page: <version>``, ``Vary: User-Agent, Accept`` and ``Cache-Control:
  private, no-store`` so no shared cache ever gives an Agent Page to a person.

The edge key is never written into the generated code: each platform reads it from its secret store.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.agent_pages import bots

PLATFORMS = {
    "cloudflare": "Cloudflare Workers",
    "fastly": "Fastly (VCL)",
    "vercel": "Vercel Middleware",
    "cloudfront": "Amazon CloudFront Functions",
    "akamai": "Akamai EdgeWorkers",
}
SKIP_EXT = r"\.(css|js|mjs|map|png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|otf|eot|mp4|webm|mp3|wav|pdf|zip|gz|xml|txt|json|rss|atom|csv)$"


def _cloudflare(api: str, timeout: int) -> Dict[str, Any]:
    code = f"""// Dristik Agent Pages: Cloudflare Worker. Set the secret with: wrangler secret put AXP_KEY
const API = "{api}";
const TIMEOUT_MS = {timeout};
const BOT = /({bots.ua_pattern()})/i;
const SKIP = /{SKIP_EXT}/i;

export default {{
  async fetch(request, env, ctx) {{
    const url = new URL(request.url);
    const ua = request.headers.get("user-agent") || "";
    const probe = request.headers.get("x-axp-probe");
    if (!["GET", "HEAD"].includes(request.method) || SKIP.test(url.pathname) || (!BOT.test(ua) && !probe)) {{
      return fetch(request);
    }}
    try {{
      const r = await fetch(`${{API}}/api/v1/axp/edge/resolve`, {{
        method: "POST",
        headers: {{ "content-type": "application/json", "x-axp-key": env.AXP_KEY }},
        body: JSON.stringify({{ url: request.url, ua, ip: request.headers.get("cf-connecting-ip"),
                               accept: request.headers.get("accept") || "", probe }}),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      }});
      if (!r.ok) return fetch(request);
      const d = await r.json();
      if (d.decision !== "serve") return fetch(request);
      // Bodies are immutable per version, so they are cached at the edge under the version id.
      const key = new Request(`${{API}}/api/v1/axp/edge/page/${{d.version_id}}?format=${{d.format}}`);
      const cache = caches.default;
      let page = await cache.match(key);
      if (!page) {{
        page = await fetch(key, {{ headers: {{ "x-axp-key": env.AXP_KEY }}, signal: AbortSignal.timeout(TIMEOUT_MS) }});
        if (!page.ok) return fetch(request);
        ctx.waitUntil(cache.put(key, page.clone()));
      }}
      const h = new Headers(page.headers);
      h.set("x-agent-page", d.version_id);
      h.set("vary", "User-Agent, Accept");
      h.set("cache-control", "private, no-store");
      if (d.canonical) h.set("link", `<${{d.canonical}}>; rel="canonical"`);
      return new Response(request.method === "HEAD" ? null : page.body, {{ status: 200, headers: h }});
    }} catch (e) {{
      return fetch(request);
    }}
  }},
}};
"""
    steps = ["Create a Worker (wrangler init) and paste this script as the entry point.",
             "Run: wrangler secret put AXP_KEY, and paste the edge key from the Deployments screen.",
             "Add a route for your site (for example example.com/*) to the Worker.",
             "Run Verify deployment on a published page before turning delivery on."]
    return {"filename": "worker.js", "language": "javascript", "code": code, "setup": steps}


def _vercel(api: str, timeout: int) -> Dict[str, Any]:
    code = f"""// Dristik Agent Pages: Next.js middleware on Vercel. Set AXP_KEY in Project Settings → Environment Variables.
import {{ NextRequest, NextResponse }} from "next/server";

const API = "{api}";
const TIMEOUT_MS = {timeout};
const BOT = /({bots.ua_pattern()})/i;
const SKIP = /{SKIP_EXT}/i;

export const config = {{ matcher: ["/((?!_next/|api/|favicon.ico).*)"] }};

export async function middleware(req: NextRequest) {{
  const ua = req.headers.get("user-agent") || "";
  const probe = req.headers.get("x-axp-probe");
  if (!["GET", "HEAD"].includes(req.method) || SKIP.test(req.nextUrl.pathname) || (!BOT.test(ua) && !probe)) {{
    return NextResponse.next();
  }}
  try {{
    const key = process.env.AXP_KEY || "";
    const ip = req.headers.get("x-real-ip") || (req.headers.get("x-forwarded-for") || "").split(",")[0].trim();
    const r = await fetch(`${{API}}/api/v1/axp/edge/resolve`, {{
      method: "POST",
      headers: {{ "content-type": "application/json", "x-axp-key": key }},
      body: JSON.stringify({{ url: req.url, ua, ip, accept: req.headers.get("accept") || "", probe }}),
      signal: AbortSignal.timeout(TIMEOUT_MS),
      cache: "no-store",
    }});
    if (!r.ok) return NextResponse.next();
    const d = await r.json();
    if (d.decision !== "serve") return NextResponse.next();
    const page = await fetch(`${{API}}/api/v1/axp/edge/page/${{d.version_id}}?format=${{d.format}}`, {{
      headers: {{ "x-axp-key": key }}, signal: AbortSignal.timeout(TIMEOUT_MS),
    }});
    if (!page.ok) return NextResponse.next();
    const h = new Headers({{ "content-type": page.headers.get("content-type") || "text/html; charset=utf-8",
                            "x-agent-page": d.version_id, vary: "User-Agent, Accept", "cache-control": "private, no-store" }});
    if (d.canonical) h.set("link", `<${{d.canonical}}>; rel="canonical"`);
    return new NextResponse(req.method === "HEAD" ? null : page.body, {{ status: 200, headers: h }});
  }} catch {{
    return NextResponse.next();
  }}
}}
"""
    steps = ["Save this as middleware.ts at the root of the Next.js project (next to app/ or pages/).",
             "Add AXP_KEY (the edge key) in Project Settings → Environment Variables, then redeploy.",
             "If the project already has middleware, call this function first and return its response when it serves.",
             "Run Verify deployment on a published page before turning delivery on."]
    return {"filename": "middleware.ts", "language": "typescript", "code": code, "setup": steps}


def _fastly(api_host: str, timeout: int) -> Dict[str, Any]:
    code = f"""# Dristik Agent Pages: Fastly VCL snippets.
# Requires: a backend named F_dristik_axp for {api_host} (port 443, TLS, SNI and certificate hostname {api_host},
# first-byte timeout {timeout} ms) and an edge dictionary named axp_config with the item "key" = the edge key.

# --- recv snippet (priority 10)
if (req.restarts == 0 && (req.method == "GET" || req.method == "HEAD")
    && req.url.path !~ "{SKIP_EXT}"
    && (req.http.User-Agent ~ "(?i)({bots.ua_pattern()})" || req.http.X-AXP-Probe)) {{
  set req.http.X-AXP-Orig-Host = req.http.host;
  set req.http.X-AXP-Orig-Url = req.url;
  set req.http.X-AXP-Original-Url = "https://" req.http.host req.url;
  set req.http.X-AXP-Client-IP = client.ip;
  set req.http.X-AXP-Key = table.lookup(axp_config, "key", "");
  set req.http.X-AXP-Mode = "signal";
  set req.backend = F_dristik_axp;
  set req.http.host = "{api_host}";
  set req.url = "/api/v1/axp/edge/serve";
  return(pass);
}}

# --- fetch snippet: anything but a served Agent Page goes back to the normal site
if (req.http.X-AXP-Orig-Url && req.restarts == 0 && (beresp.status != 200 || !beresp.http.X-Agent-Page)) {{
  set req.http.host = req.http.X-AXP-Orig-Host;
  set req.url = req.http.X-AXP-Orig-Url;
  unset req.http.X-AXP-Key;
  unset req.http.X-AXP-Orig-Url;
  restart;
}}

# --- error snippet: the delivery endpoint could not be reached
if (req.http.X-AXP-Orig-Url && req.restarts == 0) {{
  set req.http.host = req.http.X-AXP-Orig-Host;
  set req.url = req.http.X-AXP-Orig-Url;
  unset req.http.X-AXP-Key;
  unset req.http.X-AXP-Orig-Url;
  restart;
}}

# --- deliver snippet
if (resp.http.X-Agent-Page) {{
  set resp.http.Vary = "User-Agent, Accept";
  set resp.http.Cache-Control = "private, no-store";
}}
"""
    steps = [f"Add a host backend named F_dristik_axp pointing to {api_host} over TLS.",
             "Create an edge dictionary named axp_config with the item key = the edge key.",
             "Add the four snippets (recv, fetch, error, deliver) as VCL snippets of those types and activate the version.",
             "The recv snippet passes bot requests (never cached), so a person never receives an Agent Page.",
             "Run Verify deployment on a published page before turning delivery on."]
    return {"filename": "agent-pages.vcl", "language": "vcl", "code": code, "setup": steps}


def _cloudfront(api_host: str, timeout: int) -> Dict[str, Any]:
    code = f"""// Dristik Agent Pages: CloudFront Function (cloudfront-js-2.0, viewer request).
// Associate a KeyValueStore holding the item axp_key = the edge key.
import cf from "cloudfront";

const kvs = cf.kvs();
const API_HOST = "{api_host}";
const BOT = /({bots.ua_pattern()})/i;
const SKIP = /{SKIP_EXT}/i;

function qs(q) {{
  const parts = [];
  for (const k in q) {{
    const v = q[k];
    if (v.multiValue) v.multiValue.forEach((m) => parts.push(k + "=" + m.value));
    else parts.push(k + (v.value === "" ? "" : "=" + v.value));
  }}
  return parts.length ? "?" + parts.join("&") : "";
}}

async function handler(event) {{
  const req = event.request;
  const h = req.headers;
  const ua = h["user-agent"] ? h["user-agent"].value : "";
  const probe = h["x-axp-probe"];
  if (h["x-axp-bypass"] || (req.method !== "GET" && req.method !== "HEAD") || SKIP.test(req.uri) || (!BOT.test(ua) && !probe)) {{
    return req;
  }}
  let key;
  try {{ key = await kvs.get("axp_key"); }} catch (e) {{ return req; }}
  h["x-axp-original-url"] = {{ value: "https://" + h.host.value + req.uri + qs(req.querystring) }};
  h["x-axp-client-ip"] = {{ value: event.viewer.ip }};
  h["x-axp-key"] = {{ value: key }};
  h["x-axp-mode"] = {{ value: "proxy" }};
  cf.updateRequestOrigin({{
    domainName: API_HOST,
    originAccessControlConfig: {{ enabled: false }},
    timeouts: {{ readTimeout: 30, connectionTimeout: {max(1, min(10, timeout // 1000 or 1))} }},
  }});
  req.uri = "/api/v1/axp/edge/serve";
  req.querystring = {{}};
  return req;
}}
"""
    steps = ["Create a KeyValueStore with the item axp_key = the edge key, and associate it with the function.",
             "Create the function on runtime cloudfront-js-2.0, paste this code, publish it, and associate it with the "
             "default cache behaviour as a viewer request function.",
             "On that behaviour, use an origin request policy that forwards User-Agent, Accept and the x-axp-* headers, "
             "and a cache policy that includes User-Agent in the cache key (or CachingDisabled).",
             "Set Origin URL in Agent Page settings: CloudFront Functions cannot call out, so for bot requests Dristik "
             "fetches the normal page from that origin when it decides not to serve an Agent Page.",
             "Run Verify deployment on a published page before turning delivery on."]
    return {"filename": "agent-pages-cloudfront.js", "language": "javascript", "code": code, "setup": steps}


def _akamai(api: str, timeout: int) -> Dict[str, Any]:
    code = f"""// Dristik Agent Pages: Akamai EdgeWorkers (responseProvider). Store AXP_KEY in Property Manager variable PMUSER_AXP_KEY.
import {{ httpRequest }} from "http-request";
import {{ createResponse }} from "create-response";

const API = "{api}";
const TIMEOUT_MS = {timeout};
const BOT = /({bots.ua_pattern()})/i;
const SKIP = /{SKIP_EXT}/i;

export async function responseProvider(request) {{
  const ua = (request.getHeader("user-agent") || [""])[0];
  const probe = (request.getHeader("x-axp-probe") || [""])[0] || undefined;
  const fullUrl = `${{request.scheme}}://${{request.host}}${{request.url}}`;
  if (!["GET", "HEAD"].includes(request.method) || SKIP.test(request.path) || (!BOT.test(ua) && !probe)) {{
    return httpRequest(fullUrl);
  }}
  try {{
    const key = request.getVariable("PMUSER_AXP_KEY") || "";
    const ip = (request.getHeader("true-client-ip") || request.getHeader("x-forwarded-for") || [""])[0].split(",")[0].trim();
    const res = await httpRequest(`${{API}}/api/v1/axp/edge/resolve`, {{
      method: "POST",
      headers: {{ "content-type": ["application/json"], "x-axp-key": [key] }},
      body: JSON.stringify({{ url: fullUrl, ua, ip, accept: (request.getHeader("accept") || [""])[0], probe }}),
      timeout: TIMEOUT_MS,
    }});
    if (!res.ok) return httpRequest(fullUrl);
    const d = await res.json();
    if (d.decision !== "serve") return httpRequest(fullUrl);
    const page = await httpRequest(`${{API}}/api/v1/axp/edge/page/${{d.version_id}}?format=${{d.format}}`, {{
      headers: {{ "x-axp-key": [key] }},
      timeout: TIMEOUT_MS,
    }});
    if (!page.ok) return httpRequest(fullUrl);
    const body = request.method === "HEAD" ? "" : await page.text();
    const headers = {{
      "content-type": [page.getHeader("content-type")?.[0] || "text/html; charset=utf-8"],
      "x-agent-page": [d.version_id],
      vary: ["User-Agent, Accept"],
      "cache-control": ["private, no-store"],
    }};
    if (d.canonical) headers.link = [`<${{d.canonical}}>; rel="canonical"`];
    return createResponse(200, headers, body);
  }} catch (_err) {{
    return httpRequest(fullUrl);
  }}
}}
"""
    steps = [
        "Create an Akamai EdgeWorker bundle containing main.js (below) and bundle.json.",
        "In Property Manager, define a hidden variable PMUSER_AXP_KEY containing your Dristik edge key.",
        "Attach the EdgeWorker behavior to HTML page routes and ensure User-Agent is in the cache key or bypasses shared cache for AI bots.",
        "Run Verify deployment on a published page before enabling delivery.",
    ]
    return {"filename": "main.js", "language": "javascript", "code": code, "setup": steps}


def script(platform: str, api_base: str, settings: Dict[str, Any]) -> Dict[str, Any]:
    if platform not in PLATFORMS:
        raise ValueError(f"platform must be one of {', '.join(PLATFORMS)}.")
    api = api_base.rstrip("/")
    host = api.split("://", 1)[-1].split("/", 1)[0]
    timeout = int(settings.get("edge_timeout_ms") or 1500)
    out = {"cloudflare": lambda: _cloudflare(api, timeout), "vercel": lambda: _vercel(api, timeout),
           "fastly": lambda: _fastly(host, timeout), "cloudfront": lambda: _cloudfront(host, timeout),
           "akamai": lambda: _akamai(api, timeout)}[platform]()
    notes: List[str] = [
        "Only requests whose user agent names a known AI crawler reach Dristik; everything else is untouched.",
        "Any error or timeout serves the normal page.",
        "Dristik verifies the crawler (published IP ranges or reverse DNS) on every request; spoofed crawlers get the normal page.",
    ]
    if platform == "cloudfront":
        notes.append("CloudFront Functions cannot make network calls, so bot requests are routed to Dristik, which serves the Agent "
                     "Page or fetches the normal page from your Origin URL. If Dristik is unreachable those bot requests fail; "
                     "add an origin group with failover to your site origin to cover that.")
    if platform == "fastly":
        notes.append("Fastly asks Dristik and, on any answer other than an Agent Page, restarts the request against your normal backend.")
    return {"platform": platform, "name": PLATFORMS[platform], **out, "notes": notes, "api_base": api}
