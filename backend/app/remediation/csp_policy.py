"""Site-specific Content-Security-Policy recommendation (blueprint SEO-02).

A generic CSP either breaks a site (blocking a real analytics, chat or font origin) or
protects nothing (`script-src https: 'unsafe-inline'`). The recommendation is built from
the origins the crawled pages actually load, and is issued as REPORT-ONLY: browsers report
violations without blocking, so the policy can be tightened against real traffic before
it is enforced.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set

# DOM inventory key -> CSP directive
_DIRECTIVES = {
    "script": "script-src",
    "style": "style-src",
    "frame": "frame-src",
    "img": "img-src",
    "font": "font-src",
    "media": "media-src",
}

CSP_ROLLOUT_NOTE = (
    "Deploy as Content-Security-Policy-Report-Only first and collect violation reports across real traffic "
    "(including logged-in, checkout and consent-banner states the crawl could not see). Switch to the enforcing "
    "Content-Security-Policy header only when reports are clean."
)


def _g(o: Any, k: str, d: Any = None) -> Any:
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


def observed_origins(pages: Iterable[Any]) -> Dict[str, List[str]]:
    merged: Dict[str, Set[str]] = {k: set() for k in _DIRECTIVES}
    inline: Set[str] = set()
    for p in pages or []:
        ro = _g(p, "resource_origins") or {}
        for kind, origins in ro.items():
            if kind in merged:
                merged[kind].update(o for o in origins or [] if o)
        for kind in (_g(p, "inline_resource_kinds") or []):
            inline.add(kind)
    out = {k: sorted(v) for k, v in merged.items()}
    out["_inline"] = sorted(inline)
    return out


def build_report_only_csp(pages: Iterable[Any]) -> Dict[str, Any]:
    """Return {"header": name, "value": policy, "observed": origins, "note": rollout guidance}.

    ``observed`` is empty when the crawl recorded no origin inventory (older crawls). The
    caller must then say so rather than present a generic policy as site-specific.
    """
    obs = observed_origins(pages)
    have_inventory = any(obs[k] for k in _DIRECTIVES) or bool(obs["_inline"])
    parts = ["default-src 'self'"]
    for kind, directive in _DIRECTIVES.items():
        sources = ["'self'"] + obs[kind]
        if kind == "img":
            sources.append("data:")
        if kind in obs["_inline"] and kind in ("script", "style"):
            # Observed inline code: keep the page working while reports reveal what to hash or move.
            sources.append("'unsafe-inline'")
        parts.append(f"{directive} {' '.join(dict.fromkeys(sources))}")
    parts += ["object-src 'none'", "base-uri 'self'", "frame-ancestors 'self'"]
    return {
        "header": "Content-Security-Policy-Report-Only",
        "value": "; ".join(parts),
        "site_specific": have_inventory,
        "observed": {k: v for k, v in obs.items() if v},
        "note": CSP_ROLLOUT_NOTE,
    }
