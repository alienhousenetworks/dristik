"""Standalone, per-module PDF reports for the workspace modules (no audit needed).

Each report has a cover, the module's section from the audit book in its detailed form (longer tables), and a
short method note. The data is a snapshot taken through the same functions the module's screens use, so the
PDF and the screen agree. PDFs are cached on disk by the snapshot's fingerprint: the same data gives the same
file; any change gives a new one.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.reports.books import workspace_sections as ws
from app.reports.books.theme import stylesheet
from app.reports.books.workspace_intel import collect_project, fingerprint

# key -> (title, kicker, lede, module keys collected, [(section title, block)], method note)
MODULES: Dict[str, Tuple[str, str, str, List[str], List[Tuple[str, Callable[..., str]]], str]] = {
    "ai_visibility": (
        "AI Visibility Monitoring", "Continuous monitoring · AI answer engines",
        "How often AI engines mention, recommend and cite the brand for the prompts you track, per engine and against competitors.",
        ["ai_visibility"], [("Visibility across AI engines", ws.ai_visibility_block)],
        "Rates count valid answers only; failed or unavailable engine responses are excluded and listed. A rate without answers is "
        "printed as Not measured, never 0%."),
    "regional": (
        "Regional AI Visibility", "Continuous monitoring · by country & language",
        "How AI visibility differs between the countries and languages you track, and where competitors lead.",
        ["regional"], [("Visibility by country & language", ws.regional_block)],
        "Each location is measured from answers collected for that location. Locations below the minimum number of answers are not compared."),
    "sources": (
        "Citation Source Intelligence", "Continuous monitoring · sources AI engines cite",
        "Which domains and pages AI engines cite when they answer your prompts, which sources favour competitors, and where to earn coverage.",
        ["sources"], [("Sources AI engines cite", ws.sources_block)],
        "Citations come from the links AI engines attach to their answers. Retrieved-but-not-cited counts only where an engine reports retrieval."),
    "perception": (
        "AI Brand Perception", "Continuous monitoring · how AI describes the brand",
        "What AI engines say about the brand, attribute by attribute, with the passages behind each score.",
        ["perception"], [("How AI engines describe the brand", ws.perception_block)],
        "Passages that mention the brand are scored with negation-aware word lists. Hedged, conditional or comparative passages stay "
        "uncertain and are not scored. Bands are Dristik's, not a universal sentiment standard."),
    "brand_vault": (
        "Brand Knowledge Vault & AI Fact-Check", "Approved brand facts",
        "The brand facts you have approved, and whether AI engines state them correctly.",
        ["brand_vault"], [("Approved facts & AI fact-check", ws.brand_vault_block)],
        "Statements in AI answers are matched to approved claims. Contradicted and outdated statements are errors; statements with "
        "no approved claim to check against are unverifiable, not wrong."),
    "journeys": (
        "Conversations & Query Fan-out", "Multi-turn AI conversations",
        "Whether the brand stays in AI answers across follow-up questions, and which fan-out questions are open opportunities.",
        ["journeys"], [("Conversations & query fan-out", ws.journeys_block)],
        "Conversations are replayed on each engine turn by turn. Fan-out questions are those AI engines report or ask next."),
    "shopping": (
        "AI Shopping & Agentic Commerce", "AI shopping surfaces · SKU visibility",
        "Whether AI shopping surfaces show, recommend and link to your actual products, with prices and availability checked against your catalogue.",
        ["shopping"], [("AI shopping surfaces & SKU visibility", ws.shopping_block)],
        "Every displayed product is matched to a SKU where possible and kept with the answer it came from. Fields a surface does not "
        "expose are reported as unobservable, never as zero."),
    "agent_pages": (
        "Agent Pages", "AI-facing page delivery",
        "Clean, fact-preserving versions of your pages for verified AI crawlers: what is published, what is served and what was saved.",
        ["agent_pages"], [("Agent Pages for AI crawlers", ws.agent_pages_block)],
        "Crawlers are verified against their operator's published IP ranges or DNS. A version is served only while it matches the live "
        "page and was re-checked recently; everyone else gets the normal page."),
    "crawler_telemetry": (
        "AI Crawler Telemetry", "CDN logs · IP-verified AI crawlers",
        "Which AI crawlers actually reach the site, whether they are who they claim to be, why they come and what they receive.",
        ["crawler_telemetry"], [("AI crawlers seen in your CDN logs", ws.crawler_block)],
        "Requests come from the CDN logs you connected. Identity is IP-verified against each operator's published ranges or DNS; "
        "user-agent-only matches are reported separately and never as verified. Intent is classified per request with its evidence."),
}

_ROOT = Path(__file__).resolve().parents[2] / "data" / "module_reports"


def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _host(project: Dict[str, Any]) -> str:
    return project.get("primary_domain") or ""


def snapshot(org_id: str, project: Dict[str, Any], module: str) -> Dict[str, Any]:
    if module not in MODULES:
        raise KeyError(module)
    return collect_project(org_id, project, MODULES[module][3])


def build_html(project: Dict[str, Any], module: str, snap: Dict[str, Any], *, for_pdf: bool) -> str:
    title, kicker, lede, _keys, sections, method = MODULES[module]
    d = SimpleNamespace(raw={"workspace": snap, "detail": True}, domain=_host(project))
    brand = ((project.get("brand") or {}).get("brand_name")) or project.get("name") or _host(project)
    date = datetime.now(timezone.utc).strftime("%d %B %Y")
    ref = f"{module.upper()}-{snap.get('fingerprint', '')[:10]}"
    cover = f"""
<section class="cover">
  <div class="mast"><div class="date">{esc(date)}</div>
    <div class="pub"><b>Dristik</b><span>Website Intelligence &amp; Assurance</span></div></div>
  <div class="cover-body">
    <div class="bars"><i></i><i></i><i></i></div>
    <div class="kicker">{esc(kicker)}</div>
    <h1>{esc(title)}</h1>
    <div class="domain">{esc(_host(project))}</div>
    <p class="lede">{esc(lede)}</p>
  </div>
  <table class="cover-foot"><thead><tr><th style="width:34%">Brand</th><th style="width:22%">Project</th><th style="width:20%">Window</th><th>Report reference</th></tr></thead>
  <tbody><tr><td>{esc(brand)}</td><td>{esc(project.get('name') or '')}</td><td class="mono">last {snap.get('window_days', 30)} days</td><td class="mono">{esc(ref)}</td></tr></tbody></table>
</section>"""
    body = []
    for i, (heading, block) in enumerate(sections, start=1):
        try:
            content = re.sub(r"^<h3>.*?</h3>", "", block(d), count=1)  # the chapter heading already names it
        except Exception as exc:  # noqa: BLE001
            content = f'<p class="note"><b>This section could not be rendered.</b> {esc(exc.__class__.__name__)}</p>'
        body.append(f'<section class="chapter{" first" if i == 1 else ""}"><div class="kicker">{esc(title)}</div>'
                    f'<h2>{esc(heading)}</h2><div class="bar"></div>{content}'
                    f'<h4>How this is measured</h4><p class="small">{esc(method)}</p></section>')
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Dristik — {esc(title)} — {esc(_host(project))}</title>'
            f'<style>{stylesheet("GEO", for_pdf=for_pdf)}</style></head><body><main class="sheet">{cover}{"".join(body)}</main></body></html>')


def _templates(project: Dict[str, Any], module: str) -> Tuple[str, str]:
    style = ("font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;font-size:8px;color:#646a70;width:100%;"
             "padding:0 19mm;display:flex;justify-content:space-between;")
    header = f'<div style="{style}"><span>Dristik · {esc(MODULES[module][0])} · {esc(_host(project))}</span><span></span></div>'
    footer = (f'<div style="{style}"><span>Confidential</span>'
              f'<span style="color:#1f2328;font-weight:700;"><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    return header, footer


def cache_path(org_id: str, project_id: str, module: str, fp: str) -> Path:
    safe = lambda v: re.sub(r"[^a-zA-Z0-9_-]", "", str(v)) or "x"  # noqa: E731
    return _ROOT / safe(org_id) / safe(project_id) / f"{safe(module)}-{safe(fp)}.pdf"


async def render_pdf(org_id: str, project: Dict[str, Any], module: str, snap: Dict[str, Any], *, regenerate: bool = False,
                     render_fn: Optional[Callable[..., Any]] = None) -> Optional[bytes]:
    path = cache_path(org_id, project["project_id"], module, fingerprint(snap))
    if not regenerate and path.is_file() and path.stat().st_size > 0:
        return path.read_bytes()
    markup = build_html(project, module, snap, for_pdf=True)
    if render_fn is not None:
        pdf = await render_fn(markup)
    else:
        from app.crawl.browser import BrowserRenderService

        header, footer = _templates(project, module)
        pdf = await BrowserRenderService.render_pdf(markup, timeout_ms=90000, header_template=header, footer_template=footer)
    if pdf:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            for old in path.parent.glob(f"{module}-*.pdf"):
                old.unlink(missing_ok=True)  # keep only the latest PDF per module
            path.write_bytes(pdf)
        except OSError:
            pass
    return pdf


def catalogue() -> List[Dict[str, str]]:
    return [{"module": k, "title": v[0], "description": v[2]} for k, v in MODULES.items()]
