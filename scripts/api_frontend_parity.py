"""Backend route ↔ frontend caller parity report.

Run from the repo root with the backend venv:
    backend/venv/bin/python scripts/api_frontend_parity.py > docs/API_FRONTEND_PARITY.md

It lists every registered FastAPI route, finds the frontend source that calls it (string and template
literal paths in frontend/src, tests excluded), and classifies routes without a caller so the gap is a
measured list rather than a guess. Classification is by path convention and is a starting point for a
human decision, not a verdict.
"""
from __future__ import annotations

import os
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("ENVIRONMENT", "development")

API_PREFIX = "/api/v1"
INTERNAL = re.compile(r"(^/health|/health$|/scim/|/oauth2/|/saml/|/axp/edge/|/serve/|/firehose/|/webhooks?/|/webhook$|/mcp\b|/oauth/|/callback|/\.well-known|/sdk/|/collect|/ingest|/track$|"
                      r"/beacon|/openapi|/docs|/redoc|/metrics$|/pixel|/events/batch|/public/|/embed)")
ADMIN = re.compile(r"(/admin\b|/system/|/staff|/superadmin|/ops/)")
DEPRECATED_OPS: set = set()
DEPRECATED = re.compile(r"(/legacy/|/v0/|/deprecated)")


def backend_routes():
    """Every route in the OpenAPI schema (routes registered with include_in_schema=False are not listed)."""
    from app.main import app
    out = []
    for path, ops in (app.openapi().get("paths") or {}).items():
        for method, op in ops.items():
            if method.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                out.append((method.upper(), path))
                if isinstance(op, dict) and op.get("deprecated"):
                    DEPRECATED_OPS.add((method.upper(), path))
    return sorted(set(out), key=lambda x: (x[1], x[0]))


def frontend_paths():
    calls = defaultdict(set)
    by_dir = defaultdict(list)
    fn_bases = defaultdict(set)
    pat = re.compile(r"""['"`](/[A-Za-z0-9_\-/{}$.:]+)""")
    for f in (ROOT / "frontend" / "src").rglob("*.ts*"):
        if ".test." in f.name or "__tests__" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        # Scoped tool panels take path prefixes as filters (prefixes={['/system/', '/contact']}); not API calls.
        text = re.sub(r"prefixes=\{\[[^\]]*\]\}", "", text)
        # Resolve file-level path constants used as prefixes: const B = '/platform'; `${B}/capabilities`.
        consts = dict(re.findall(r"""const\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*['"`](/[A-Za-z0-9_\-/{}$.:]*)['"`]""", text))
        for name, value in consts.items():
            text = text.replace("${" + name + "}", value)
        # Function bases: const base = (pid: string) => `/projects/${pid}/agent-pages`;
        for name, value in re.findall(r"""const\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\([^)]*\)\s*=>\s*`(/[^`]+)`""", text):
            fn_bases[f.parent].add(re.sub(r"\$\{[^}]*\}", "{}", value).rstrip("/"))
        # Normalise every template expression (including calls like ${encodeURIComponent(id)}) to {}.
        text = re.sub(r"\$\{[^{}`]*(?:\([^)]*\))?[^{}`]*\}", "{}", text)
        text = re.sub(r"(?:\{\})+", "{}", text)
        tpl = re.compile(r"""`\{\}(/[A-Za-z0-9_\-/{}$.:]+)""")
        # Relative export names joined onto a base in the same file: { path: 'export/urls.csv' }
        for rel in re.findall(r"""['"]([a-z0-9_\-/]+\.(?:csv|pptx|pdf|xlsx|json|zip))['"]""", text):
            by_dir[f.parent].append(("/" + rel, str(f.relative_to(ROOT))))
        for m in list(pat.finditer(text)) + list(tpl.finditer(text)):
            p = m.group(1).split("?")[0]
            p = re.sub(r"\$\{[^}]*\}", "{}", p)
            if p.startswith(API_PREFIX + "/"):
                p = p[len(API_PREFIX):]
            calls[p.rstrip("/") or "/"].add(str(f.relative_to(ROOT)))
            by_dir[f.parent].append((p, str(f.relative_to(ROOT))))
    # Hooks like useS(pid, '/settings') build `/projects/${pid}/shopping${path}`: combine every base that
    # ends in a variable with the path fragments used in the same feature folder.
    for folder, items in by_dir.items():
        bases = {p[:-2].rstrip("/") for p, _ in items if p.endswith("{}") and p.count("/") >= 2} | fn_bases.get(folder, set())
        if not bases:
            continue
        for frag, src in items:
            if not frag.startswith("/") or frag.endswith("{}") and frag.count("/") < 2:
                continue
            for b in bases:
                calls[(b + frag).rstrip("/")].add(src + " (via hook base)")
    return calls


def explore_ops():
    """Operations the Explore page exposes as generated forms (frontend/src/features/explore/capabilities.json)."""
    import json

    f = ROOT / "frontend" / "src" / "features" / "explore" / "capabilities.json"
    if not f.exists():
        return set()
    return {(o["method"].upper(), API_PREFIX + o["path"] if not o["path"].startswith(API_PREFIX) else o["path"])
            for o in json.loads(f.read_text()).get("operations", [])}


def decision_for(method: str, path: str):
    sys.path.insert(0, str(ROOT / "scripts"))
    from route_decisions import RULES

    for m, rx, decision, reason in RULES:
        if (m == "*" or m == method) and re.search(rx, path):
            return decision, reason
    return None


def to_regex(route_path: str) -> re.Pattern:
    p = route_path[len(API_PREFIX):] if route_path.startswith(API_PREFIX) else route_path
    parts = []
    for seg in p.strip("/").split("/"):
        parts.append(r"[^/]+" if seg.startswith("{") else re.escape(seg))
    return re.compile(r"^/" + "/".join(parts) + r"$")


def classify(path: str, method: str = "") -> str:
    if (method, path) in DEPRECATED_OPS or DEPRECATED.search(path):
        return "deprecated"
    if INTERNAL.search(path):
        return "internal"
    if ADMIN.search(path):
        return "admin"
    return "customer"


def main():
    routes = backend_routes()
    calls = frontend_paths()
    called, uncalled = [], defaultdict(list)
    explore = explore_ops()
    via_explore = []
    suffix_only = 0
    # Fragments such as '/catalog/changes' that hooks prefix with the project base path.
    fragments = {p: fs for p, fs in calls.items() if len([x for x in p.strip("/").split("/") if x]) >= 2}
    for method, path in routes:
        rx = to_regex(path)
        hits = sorted({f for p, fs in calls.items() if rx.match(p) for f in fs})
        if not hits:
            segs = (path[len(API_PREFIX):] if path.startswith(API_PREFIX) else path).strip("/").split("/")
            for p, fs in fragments.items():
                fseg = p.strip("/").split("/")
                tail = segs[-len(fseg):]
                if len(fseg) < len(segs) and all(t.startswith("{") or t == f or f == "{}" for t, f in zip(tail, fseg)) \
                        and sum(1 for f in fseg if f != "{}") >= 2:
                    hits.extend(fs)
            if hits:
                suffix_only += 1
        if hits:
            called.append((method, path, sorted(set(hits))))
        elif (method, path) in explore:
            via_explore.append((method, path))
        else:
            uncalled[classify(path, method)].append((method, path))
    decided, undecided = defaultdict(list), []
    for m, p in uncalled["customer"]:
        rule = decision_for(m, p)
        if rule:
            decided[rule[0]].append((m, p, rule[1]))
        else:
            undecided.append((m, p))
    if "--check" in sys.argv:
        for m, p in undecided:
            print(f"UNDECIDED {m} {p}")
        if undecided:
            print(f"{len(undecided)} customer route(s) have no screen and no decision. Add a rule to scripts/route_decisions.py, "
                  "expose it on the Explore page, build a screen, or retire it.")
            sys.exit(1)
        print("Every customer route has a screen or a decision.")
        return
    total = len(routes)
    print("# Backend API ↔ frontend parity\n")
    print("Generated by `scripts/api_frontend_parity.py` from the live FastAPI route table, `frontend/src` (tests excluded) "
          "and the decisions in `scripts/route_decisions.py`. `--check` fails if a customer route has no decision.\n")
    print(f"- Routes (method + path): **{total}**")
    print(f"- Called by a screen: **{len(called)}** ({suffix_only} matched only by a path fragment that a hook prefixes; spot-check these)")
    print(f"- On the Explore page as a generated form (no dedicated screen): **{len(via_explore)}**")
    print(f"- Retired (deprecated in OpenAPI, answering with Deprecation/Sunset headers until removal): **{len(uncalled['deprecated'])}**")
    print(f"- Customer routes with a recorded decision: **{sum(len(v) for v in decided.values())}** "
          f"({len(decided['screen'])} screen the scanner cannot follow, {len(decided['api_only'])} API-only)")
    print(f"- Customer routes with **no decision: {len(undecided)}**")
    print(f"- Admin routes with no caller: **{len(uncalled['admin'])}**; internal by design (webhooks, OAuth, SDK, health, edge): **{len(uncalled['internal'])}**\n")
    if undecided:
        print("## Undecided customer routes\n")
        for m, p in undecided:
            print(f"- `{m} {p}`")
        print()
    labels = {"screen": "Called by a screen the scanner cannot follow", "api_only": "API-only (API keys, MCP, connected AI assistants)"}
    for key in ("screen", "api_only"):
        print(f"## {labels[key]} ({len(decided[key])})\n")
        by_reason = defaultdict(list)
        for m, p, reason in decided[key]:
            by_reason[reason].append(f"`{m} {p}`")
        for reason, ops in by_reason.items():
            print(f"- {reason}\n  - " + "\n  - ".join(ops))
        print()
    for k in ("deprecated", "admin", "internal"):
        title = {"deprecated": "Retired", "admin": "Admin, no caller", "internal": "Internal by design"}[k]
        print(f"## {title} ({len(uncalled[k])})\n")
        for m, p in uncalled[k]:
            print(f"- `{m} {p}`")
        print()
    by_area = defaultdict(list)
    for m, p in via_explore:
        area = p[len(API_PREFIX):].strip("/").split("/")[0] if p.startswith(API_PREFIX) else p.strip("/").split("/")[0]
        by_area[area].append((m, p))
    print(f"## On the Explore page ({len(via_explore)})\n")
    print("These have no dedicated screen. The Explore page lists them by product area and renders a form from the OpenAPI schema.\n")
    for area in sorted(by_area, key=lambda a: -len(by_area[a])):
        print(f"- **{area}** ({len(by_area[area])}): " + ", ".join(f"`{m} {p[len(API_PREFIX):] if p.startswith(API_PREFIX) else p}`" for m, p in by_area[area]))


if __name__ == "__main__":
    main()
