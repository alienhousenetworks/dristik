"""
Headless PDF & Executive Board Deck Report Generator.
Generates multi-page vector-styled presentation decks for C-level executives.
"""
import asyncio
from collections import OrderedDict
import hashlib
import html as html_lib
import json
import logging
import os
from pathlib import Path
import re
import uuid
from typing import Dict, Any, Optional

from app.evidence_integrity import validate_score
from fastapi import APIRouter, Depends, HTTPException, Response

from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user

logger = logging.getLogger("dristik.reports")
router = APIRouter(prefix="/reports", tags=["Executive Reports"])

_RUNS_ROOT = Path(__file__).resolve().parents[2] / "data" / "runs"


# Bump when the book template changes so stale cached PDFs are not served.
BOOK_TEMPLATE_VERSION = "v9"  # v9: workspace modules (AI visibility, perception, sources, brand vault, conversations, shopping, Agent Pages)
_BOOK_FORMATS = ("html", "print", "print_html", "book", "pdf")


def _filename_part(value: Any, default: str = "report") -> str:
    """ASCII-only host/section name for a Content-Disposition filename.

    Headers are latin-1 encoded, so an internationalised domain otherwise turned the download into a 500.
    """
    host = str(value or "").replace("https://", "").replace("http://", "").split("/")[0]
    return re.sub(r"[^A-Za-z0-9._-]+", "_", host).strip("_") or default


async def _render_dristik_book(
    analysis_id: str, report: Any, book_key: str, family: str, fmt: str, download: bool, regenerate: bool
) -> Response:
    """Serve one of the five audit books (HTML viewer or two-pass PDF) from the unified renderer."""
    from app.reports.books.render import render_book_html, render_book_pdf

    from app.reports.books.publication_gate import evaluate_report_book, override_for

    workspace = await asyncio.to_thread(_workspace_snapshot, analysis_id, report)
    domain_clean = _filename_part(report.domain, "website")
    # Phase 2 publication gate: runs before the cache so a stale PDF can never bypass it.
    gate = await asyncio.to_thread(evaluate_report_book, report, family)
    overridden = gate.blocked and override_for(report, gate) is not None
    gate_state = "BLOCKED" if gate.blocked and not overridden else ("OVERRIDDEN" if overridden else "READY")
    if fmt.lower() != "pdf":
        html_out = await asyncio.to_thread(render_book_html, report, family, workspace)
        if gate_state == "BLOCKED":
            import html as _h
            banner = (
                '<div style="background:#7f1d1d;color:#fff;padding:12px 16px;font:14px sans-serif">'
                "<b>Not publishable:</b> " + "; ".join(_h.escape(b) for b in gate.blockers) + "</div>"
            )
            html_out = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + banner, html_out, count=1)
        return Response(content=html_out, media_type="text/html",
                        headers={"X-Dristik-Report-Family": family, "X-Dristik-Publication": gate_state})
    if gate_state == "BLOCKED":
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Publication gate blocked this book. Review it in HTML, fix the cause, or record a reviewer override.",
                "book": family,
                "blockers": gate.blockers,
                "fingerprint": gate.fingerprint,
            },
        )
    from app.reports.books.workspace_intel import fingerprint

    # The workspace modules change after the audit, so their fingerprint is part of the cache key:
    # new monitoring data, a new Agent Page version or an approved claim gives a freshly rendered PDF.
    # The report version is part of it too: a resumed analysis keeps its id but gets a new report.
    cache_key = f"{book_key}-{_report_version(report)}-{fingerprint(workspace)}"
    pdf_bytes = None if regenerate else _read_cached_book_pdf(analysis_id, cache_key)
    if not pdf_bytes:
        pdf_bytes = await render_book_pdf(report, family, workspace=workspace)
        if pdf_bytes:
            _write_cached_book_pdf(analysis_id, cache_key, pdf_bytes, supersedes=book_key)
            from app.reports.books.pdf_qa_gate import pdf_warnings

            _write_pdf_warnings(analysis_id, cache_key, await asyncio.to_thread(pdf_warnings, pdf_bytes, report, family))
    if not pdf_bytes:
        raise HTTPException(
            status_code=503,
            detail="PDF rendering engine is currently unavailable or timed out. "
                   "Open the report with ?format=print and use 'Print / Save as PDF' in your browser.",
        )
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{domain_clean}_{book_key}_audit_book.pdf"',
            "X-Dristik-Report-Family": family,
            "X-Dristik-Publication": gate_state,
        },
    )


def _workspace_snapshot(analysis_id: str, report: Any) -> Optional[Dict[str, Any]]:
    """Workspace modules for the project that owns the audited site (None when there is no such project)."""
    try:
        from app.orchestration.orchestrator import orchestrator
        from app.reports.books.workspace_intel import collect

        run = orchestrator.get_run(analysis_id)
        org_id = getattr(run, "org_id", None) or getattr(report, "org_id", None)
        url = getattr(run, "website_url", None) or getattr(report, "website_url", None) or getattr(report, "domain", None) or ""
        return collect(org_id, url) if org_id else None
    except Exception as exc:  # noqa: BLE001 - the audit book renders without the workspace modules
        logger.warning("Workspace modules not added to the book for %s: %s", analysis_id, exc)
        return None


def _book_cache_path(analysis_id: str, book_key: str) -> Path:
    # Audit ids are [A-Za-z0-9_-]; dropping everything else (including dots) keeps ids such as
    # ".." from resolving outside the runs root.
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(analysis_id or "")) or "unknown"
    safe_key = re.sub(r"[^a-z0-9_-]", "", str(book_key or "").lower()) or "book"
    return _RUNS_ROOT / safe_id / "books" / f"{safe_key}.{BOOK_TEMPLATE_VERSION}.pdf"


def _report_version(report: Any) -> str:
    """Changes whenever the stored report is replaced under the same analysis id."""
    raw = "|".join(str(x) for x in (
        getattr(report, "report_id", ""), getattr(report, "generated_at", ""), len(getattr(report, "findings", None) or []),
        getattr(report, "behavior_analytics", None),  # refreshed in place after the audit
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10]


def _versioned_books(analysis_id: str, book_key: str) -> list:
    """Cached PDFs of one book, newest first."""
    path = _book_cache_path(analysis_id, book_key)
    try:
        found = [p for p in path.parent.glob(f"{book_key}-*.{BOOK_TEMPLATE_VERSION}.pdf") if p.stat().st_size > 0]
        return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _read_cached_book_pdf(analysis_id: str, book_key: str) -> Optional[bytes]:
    path = _book_cache_path(analysis_id, book_key)
    try:
        if path.is_file() and path.stat().st_size > 0:
            return path.read_bytes()
    except OSError:
        return None
    return None


def _write_cached_book_pdf(analysis_id: str, book_key: str, pdf_bytes: bytes, supersedes: Optional[str] = None) -> None:
    """Cache a PDF. ``supersedes`` names the book whose older versions are removed, so one audit keeps one file per book."""
    if not pdf_bytes:
        return
    path = _book_cache_path(analysis_id, book_key)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(pdf_bytes)
        os.replace(tmp, path)  # atomic: a concurrent reader never sees half a PDF
        for old in _versioned_books(analysis_id, supersedes) if supersedes else []:
            if old != path:
                old.unlink(missing_ok=True)
                old.with_suffix(".checks.json").unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Failed to cache %s PDF for %s: %s", book_key, analysis_id, exc)


def _write_pdf_warnings(analysis_id: str, cache_key: str, warnings: list) -> None:
    try:
        _book_cache_path(analysis_id, cache_key).with_suffix(".checks.json").write_text(json.dumps(warnings), encoding="utf-8")
    except OSError as exc:
        logger.warning("PDF check result not saved for %s: %s", analysis_id, exc)


def book_pdf_warnings(analysis_id: str, report: Any, family: str) -> Optional[list]:
    """Problems found in the latest PDF of a book, or None when this report has no checked PDF yet."""
    book_key = "master" if family == "COMPLETE" else family.lower()
    for path in _versioned_books(analysis_id, f"{book_key}-{_report_version(report)}"):
        try:
            return list(json.loads(path.with_suffix(".checks.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None
    return None


def _attach_live_search_console(run: Any) -> None:
    try:
        from app.seo.business.search_console import ensure_connected_search_console
        ensure_connected_search_console(run)
    except Exception:
        return


class ExecutiveDeckGenerator:
    """
    Renders presentation-ready editorial executive board deck HTML/Vector templates.
    """

    def render_executive_deck_html(self, run_data: Dict[str, Any]) -> str:
        # Domain, narrative and roadmap text come from the crawled site and the model: escape all of it.
        run_data = {
            k: html_lib.escape(v) if isinstance(v, str) else [html_lib.escape(str(x)) for x in v] if isinstance(v, list) else v
            for k, v in run_data.items()
        }
        domain = run_data.get("domain") or "unspecified"
        dossier_score = validate_score(run_data.get("dossier_score"))
        if dossier_score is not None:
            grade = run_data.get("dossier_grade")
            grade_text = f" [GRADE {grade}]" if grade and grade not in {"—", "-", "N/A"} else ""
            score_display = f"{dossier_score:.1f}/100{grade_text}"
        else:
            score_display = "NOT MEASURED"

        created_at = run_data.get("created_at") or "Timestamp unavailable"
        human_perspective = run_data.get("human_visitor_perspective") or "No visitor-perspective note was sealed for this run."
        search_perspective = run_data.get("search_engine_perspective") or "No search-engine perspective was sealed for this run."
        ai_perspective = run_data.get("ai_answer_engine_perspective") or "No answer-engine perspective was sealed for this run."

        story_summary = run_data.get("story_summary") or "No executive narrative was sealed for this run."
        lead_opp = run_data.get("primary_strategic_opportunity") or "No next action was sealed for this run."
        what_site_gets_right = run_data.get("what_site_gets_right") or "No baseline strengths recorded from unverified claims."
        what_is_holding_it_back = run_data.get("what_is_holding_it_back") or "No primary constraint recorded from unverified claims."
        r7 = run_data.get("roadmap_7_days") or []
        r30 = run_data.get("roadmap_30_days") or []
        r90 = run_data.get("roadmap_90_days") or []
        r7_desc = "; ".join(r7[:2]) if r7 else "No 7-day action items recorded for this run."
        r30_desc = "; ".join(r30[:2]) if r30 else "No 30-day action items recorded for this run."
        r90_desc = "; ".join(r90[:2]) if r90 else "No 90-day action items recorded for this run."

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Dristik Executive Intelligence Publication - {domain}</title>
    <style>
        @page {{ size: A4 landscape; margin: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
            background: #111827;
            color: #f8fafc;
            margin: 0;
            padding: 0;
            -webkit-print-color-adjust: exact;
        }}
        .slide {{
            width: 100vw;
            height: 100vh;
            box-sizing: border-box;
            padding: 50px 70px;
            page-break-after: always;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            background: #111827;
            border-bottom: 2px solid #1e293b;
        }}
        .header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 16px;
            font-family: monospace;
            font-size: 11px;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            color: #64748b;
        }}
        .header-brand {{
            font-weight: 800;
            color: #0f766e;
            letter-spacing: 0.18em;
        }}
        .classification {{
            background: rgba(100, 116, 139, 0.12);
            border: 1px solid rgba(100, 116, 139, 0.4);
            color: #cbd5e1;
            padding: 2px 8px;
            border-radius: 4px;
            font-weight: 700;
        }}
        .hero-title {{
            font-family: Georgia, serif;
            font-size: 42px;
            font-weight: 400;
            margin: 15px 0 8px 0;
            color: #ffffff;
            letter-spacing: -0.02em;
        }}
        .hero-subtitle {{
            font-family: monospace;
            font-size: 13px;
            color: #0f766e;
            letter-spacing: 0.15em;
            text-transform: uppercase;
        }}
        .lead-narrative {{
            font-family: Georgia, serif;
            font-size: 18px;
            line-height: 1.6;
            color: #94a3b8;
            max-width: 900px;
            border-left: 2px solid #0f766e;
            padding-left: 16px;
            margin-top: 15px;
        }}
        .grid-3 {{
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 24px;
        }}
        .grid-2 {{
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 24px;
        }}
        .card {{
            background: #111827;
            border-radius: 8px;
            padding: 20px;
            border: 1px solid #1e293b;
        }}
        .card-kicker {{
            font-family: monospace;
            font-size: 10px;
            color: #0f766e;
            text-transform: uppercase;
            letter-spacing: 0.15em;
            margin-bottom: 6px;
        }}
        .card-title {{
            font-family: Georgia, serif;
            font-size: 18px;
            color: #ffffff;
            margin: 0 0 10px 0;
        }}
        .card p {{
            font-size: 13px;
            line-height: 1.55;
            color: #94a3b8;
            margin: 0;
        }}
        .score-box {{
            display: inline-flex;
            align-items: baseline;
            gap: 10px;
            background: rgba(56, 189, 248, 0.1);
            border: 1px solid #0f766e;
            border-radius: 8px;
            padding: 14px 24px;
            font-family: monospace;
            font-size: 26px;
            font-weight: 700;
            color: #0f766e;
        }}
        .footer {{
            display: flex;
            justify-content: space-between;
            font-family: monospace;
            font-size: 11px;
            color: #475569;
            border-top: 1px solid #1e293b;
            padding-top: 14px;
        }}
    </style>
</head>
<body>
    <!-- SLIDE 1: COVER -->
    <div class="slide">
        <div class="header">
            <div class="header-brand">DRISTIK // DIGITAL INTELLIGENCE PUBLICATION</div>
            <div class="classification">RESTRICTED // C-SUITE DOSSIER</div>
        </div>
        <div>
            <div class="hero-subtitle">Technical Audit &amp; Advisory</div>
            <div class="hero-title">{domain}</div>
            <div class="score-box">OVERALL INDEX: {score_display}</div>
            <div class="lead-narrative">
                {story_summary}
            </div>
        </div>
        <div class="footer">
            <div>CONFIDENTIAL &amp; PROPRIETARY // PREPARED FOR {domain}</div>
            <div>AUDIT EXECUTION: {created_at} · SLIDE 1 OF 5</div>
        </div>
    </div>

    <!-- SLIDE 2: 3-WAY PERSPECTIVE -->
    <div class="slide">
        <div class="header">
            <div class="header-brand">01 // TRI-PERSPECTIVE COGNITIVE DIAGNOSIS</div>
            <div>{domain}</div>
        </div>
        <div>
            <div class="hero-subtitle">Cognitive Divergence Analysis</div>
            <div class="hero-title">Three Classes of Digital Consumers</div>
            <p style="color: #94a3b8; font-size: 14px; margin-bottom: 24px;">How the target property is evaluated across human visitors, search engines, and generative AI models.</p>
            <div class="grid-3">
                <div class="card">
                    <div class="card-kicker">01 // HUMAN VISITOR</div>
                    <div class="card-title">CRO &amp; Value Proposition</div>
                    <p>{human_perspective}</p>
                </div>
                <div class="card">
                    <div class="card-kicker">02 // SEARCH SPIDER</div>
                    <div class="card-title">Traditional SEO Crawl</div>
                    <p>{search_perspective}</p>
                </div>
                <div class="card">
                    <div class="card-kicker">03 // ANSWER ENGINES</div>
                    <div class="card-title">Generative AI Citations</div>
                    <p>{ai_perspective}</p>
                </div>
            </div>
        </div>
        <div class="footer">
            <div>DRISTIK AUTONOMOUS INTELLIGENCE SYSTEMS</div>
            <div>SLIDE 2 OF 5</div>
        </div>
    </div>

    <!-- SLIDE 3: STRATEGIC GROWTH CATALYST -->
    <div class="slide">
        <div class="header">
            <div class="header-brand">02 // STRATEGIC PRIORITIES &amp; IMPACT</div>
            <div>{domain}</div>
        </div>
        <div>
            <div class="hero-subtitle">Primary Commercial Opportunity</div>
            <div class="hero-title">Highest-Impact Growth Catalyst</div>
            <div class="card" style="padding: 30px; margin-top: 15px;">
                <p style="font-family: Georgia, serif; font-size: 20px; line-height: 1.6; color: #f1f5f9;">
                    "{lead_opp}"
                </p>
            </div>
            <div class="grid-2" style="margin-top: 20px;">
                <div class="card">
                    <div class="card-kicker">VERIFIED STRENGTH</div>
                    <div class="card-title">What The Site Gets Right</div>
                    <p>{what_site_gets_right}</p>
                </div>
                <div class="card">
                    <div class="card-kicker">PRIMARY GAP</div>
                    <div class="card-title">What Is Holding It Back</div>
                    <p>{what_is_holding_it_back}</p>
                </div>
            </div>
        </div>
        <div class="footer">
            <div>DRISTIK AUTONOMOUS INTELLIGENCE SYSTEMS</div>
            <div>SLIDE 3 OF 5</div>
        </div>
    </div>

    <!-- SLIDE 4: 90-DAY EXECUTION TIMELINE -->
    <div class="slide">
        <div class="header">
            <div class="header-brand">03 // 90-DAY IMPLEMENTATION ROADMAP</div>
            <div>{domain}</div>
        </div>
        <div>
            <div class="hero-subtitle">Engineering Execution Sprints</div>
            <div class="hero-title">NOW / NEXT / ONGOING Milestones</div>
            <div class="grid-3" style="margin-top: 24px;">
                <div class="card">
                    <div class="card-kicker">PHASE 1 // NOW (1–7 DAYS)</div>
                    <div class="card-title">Critical Remediation</div>
                    <p>{r7_desc}</p>
                </div>
                <div class="card">
                    <div class="card-kicker">PHASE 2 // NEXT (8–30 DAYS)</div>
                    <div class="card-title">Strategic Optimization</div>
                    <p>{r30_desc}</p>
                </div>
                <div class="card">
                    <div class="card-kicker">PHASE 3 // ONGOING (31–90 DAYS)</div>
                    <div class="card-title">Systemic Assurance</div>
                    <p>{r90_desc}</p>
                </div>
            </div>
        </div>
        <div class="footer">
            <div>DRISTIK AUTONOMOUS INTELLIGENCE SYSTEMS</div>
            <div>SLIDE 4 OF 5</div>
        </div>
    </div>

    <!-- SLIDE 5: METHODOLOGY & SIGN-OFF -->
    <div class="slide">
        <div class="header">
            <div class="header-brand">04 // METHODOLOGY &amp; LIMITATIONS</div>
            <div>{domain}</div>
        </div>
        <div>
            <div class="hero-subtitle">Governance Protocol</div>
            <div class="hero-title">Evidence and measurement limitations</div>
            <div class="lead-narrative">
                Only measurements supported by the underlying audit data should be treated as observed results. Inferred, estimated, simulated, unavailable, and untested items must be labelled explicitly; the report does not imply that every provider or engine was queried.
            </div>
            <div class="grid-2" style="margin-top: 25px;">
                <div class="card">
                    <div class="card-kicker">EVIDENCE LEDGER INTEGRITY</div>
                    <p>Evidence references and source details should be inspected in the report ledger. Cryptographic integrity is claimed only where hashes are present and validated.</p>
                </div>
                <div class="card">
                    <div class="card-kicker">ACCEPTANCE CRITERIA</div>
                    <p>Remediation is complete only after an authorized change and a fresh verification check. A recommendation alone is not proof that a fix was applied.</p>
                </div>
            </div>
        </div>
        <div class="footer">
            <div>DRISTIK ADVISORY SYSTEMS // ALL RIGHTS RESERVED</div>
            <div>SLIDE 5 OF 5</div>
        </div>
    </div>
</body>
</html>"""
        return html


_deck_gen: Optional[ExecutiveDeckGenerator] = None


def get_executive_deck_generator() -> ExecutiveDeckGenerator:
    global _deck_gen
    if _deck_gen is None:
        _deck_gen = ExecutiveDeckGenerator()
    return _deck_gen


@router.get("/{analysis_id}/executive-deck")
def get_executive_deck(
    analysis_id: str,
    format: str = "html",
    user: UserIdentity = Depends(get_current_user)
):
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    p = getattr(report, "three_way_comparison", None) or getattr(report, "perspective", None) if report else None
    human_p = getattr(p, "human_visitor_perspective", None) if p else None
    search_p = getattr(p, "search_engine_perspective", None) if p else None
    ai_p = getattr(p, "ai_answer_engine_perspective", None) if p else None

    score = None
    dossier_grade = None
    if report is not None:
        try:
            from app.domain.scoring.displayed_score import displayed_composite, grade_for_displayed
            payload = report.model_dump(mode="json") if hasattr(report, "model_dump") else None
            score = displayed_composite(payload) if payload else None
            if score is not None:
                dossier_grade = grade_for_displayed(score)
        except Exception:
            logger.info("executive deck dossier score unavailable")
    date_str = (getattr(report, "generated_at", None) if report else None) or getattr(run, "created_at", None) or "Measured on audit execution"
    domain_val = (getattr(report, "domain", None) if report else None) or getattr(run, "domain", None) or getattr(run, "website_url", "unspecified")
    story_summary = getattr(report, "story_summary", None) if report else None
    primary_opp = getattr(report, "primary_strategic_opportunity", None) if report else None

    # Render dynamic institutional vector HTML presentation if report is available
    if report:
        try:
            from app.agents.deck.coordinator import generate_executive_html_deck
            html_content, _ = generate_executive_html_deck(report)
        except Exception as e:
            logger.warning("Falling back to template HTML deck: %s", e)
            gen = get_executive_deck_generator()
            html_content = gen.render_executive_deck_html({
                "domain": domain_val,
                "dossier_score": score,
                "dossier_grade": dossier_grade,
                "created_at": str(date_str),
                "human_visitor_perspective": human_p,
                "search_engine_perspective": search_p,
                "ai_answer_engine_perspective": ai_p,
                "story_summary": story_summary,
                "primary_strategic_opportunity": primary_opp,
                "what_site_gets_right": "; ".join(getattr(report, "what_site_gets_right", None) or []) if isinstance(getattr(report, "what_site_gets_right", None), list) else getattr(report, "what_site_gets_right", None),
                "what_is_holding_it_back": "; ".join(getattr(report, "what_is_holding_it_back", None) or []) if isinstance(getattr(report, "what_is_holding_it_back", None), list) else getattr(report, "what_is_holding_it_back", None),
                "roadmap_7_days": [r.title for r in (getattr(report, "roadmap_7_days", []) or [])],
                "roadmap_30_days": [r.title for r in (getattr(report, "roadmap_30_days", []) or [])],
                "roadmap_90_days": [r.title for r in (getattr(report, "roadmap_90_days", []) or [])],
            })
    else:
        gen = get_executive_deck_generator()
        html_content = gen.render_executive_deck_html({
            "domain": domain_val,
            "dossier_score": score,
            "dossier_grade": dossier_grade,
            "created_at": str(date_str),
            "human_visitor_perspective": human_p,
            "search_engine_perspective": search_p,
            "ai_answer_engine_perspective": ai_p,
            "story_summary": story_summary,
            "primary_strategic_opportunity": primary_opp,
        })

    if format == "json":
        return {
            "analysis_id": analysis_id,
            "status": "READY",
            "format": "vector_html",
            "html_length": len(html_content),
        }

    return Response(content=html_content, media_type="text/html")


@router.get("/{analysis_id}/deck.pptx")
def get_presentation_deck_pptx(
    analysis_id: str,
    mode: str = "standard",
    user: UserIdentity = Depends(get_current_user)
):
    """
    Generates and streams the PowerPoint (.pptx) executive presentation deck.
    Default `mode='standard'` delivers the condensed AI-narrated 12–20 / 25–40 slide story;
    pass `mode='legacy_full'` to retain the legacy 76-slide deck during transition.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.agents.deck.coordinator import generate_executive_pptx_deck
    pptx_bytes, blueprint = generate_executive_pptx_deck(report, mode=mode)

    domain_clean = _filename_part(report.domain, "executive_deck")
    filename = f"{domain_clean}_executive_deck_{blueprint.total_slides}_slides.pptx"
    doc_narr = (getattr(report, "document_narratives", None) or {}).get("executive_ppt") or {}
    narr_mode = str(doc_narr.get("narrative_mode") or getattr(report, "narrative_mode", "deterministic_fallback"))

    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Dristik-Slide-Count": str(blueprint.total_slides),
            "X-Dristik-Dedup-Token": blueprint.dedup_verification_token,
            "X-Dristik-Narrative-Mode": narr_mode,
        }
    )


@router.get("/{analysis_id}/deck-manifest")
def get_presentation_deck_manifest(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Returns the structured slide blueprint manifest, chart specifications,
    lint results, and non-repetition verification proof for the presentation deck.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.agents.deck.coordinator import get_deck_orchestrator

    domain = report.domain or "audit"
    deck_orchestrator = get_deck_orchestrator()
    populated = deck_orchestrator.build_blueprint(report)

    return {
        "analysis_id": analysis_id,
        "domain": domain,
        "total_slides": populated.total_slides,
        "modules": populated.modules,
        "dedup_verification_token": populated.dedup_verification_token,
        "zero_repetition_verified": bool(populated.lint_result.passed) if populated.lint_result else False,
        "provenance_hash": populated.provenance_hash,
        "data_quota_ratio": populated.data_quota_ratio,
        "lint_result": populated.lint_result.model_dump() if populated.lint_result else None,
        "slides": [s.model_dump() for s in populated.slides]
    }


@router.get("/{analysis_id}/seo/enterprise")
def get_enterprise_seo_assessment(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Enterprise SEO assessment for one sealed run.

    The caller must already be allowed to read the analysis. Another
    organization's run is rejected by require_analysis.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )
    from app.seo.enterprise.assessment_cache import get_enterprise_assessment

    return get_enterprise_assessment(report, analysis_id=analysis_id, org_id=str(getattr(run, "org_id", "") or ""))


@router.get("/{analysis_id}/seo-report")
async def get_complete_seo_report(
    analysis_id: str,
    format: str = "html",
    template: str = "book",
    profile: Optional[str] = None,
    download: bool = False,
    regenerate: bool = False,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Renders the complete publication-grade SEO Audit Book & Remediation Report.
    profile='complete_book'|'executive'|'technical'|'content'|'remediation'|'verification'|'evidence':
        routes through the 63-chapter + 9-appendix EnterprisePdfEngine with 11-part chapter anatomy.
    template='book': returns the master book publication layout (default).
    template='classic': returns legacy 20-section presentation.
    format='html' | 'print': returns publication A4 HTML document.
    format='pdf': returns real application/pdf. Set download=true for attachment disposition.
    format='json': returns structured JSON payload.
    """
    run = require_analysis(analysis_id, user)
    await asyncio.to_thread(_attach_live_search_console, run)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    if not profile and template.lower() not in ("classic", "legacy") and format.lower() in _BOOK_FORMATS:
        return await _render_dristik_book(analysis_id, report, "seo", "SEO", format, download, regenerate)

    if not profile and format.lower() == "pdf" and template.lower() != "classic":
        profile = "complete_book"

    if profile:
        from app.routers.seo_unified_api_router import _resolve_audit_bundle
        from app.seo.reporting.enterprise_pdf_engine import enterprise_pdf_engine

        bundle = await asyncio.to_thread(_resolve_audit_bundle, analysis_id, user)
        domain_clean = _filename_part(report.domain, "website")
        raw_rep = report.model_dump() if hasattr(report, "model_dump") else {}
        report_data = {
            **raw_rep,
            "domain": domain_clean,
            "analysis_id": analysis_id,
            "crawl_manifest": {"pages": bundle["pages"]},
            "findings": bundle["findings"],
            "evidence": bundle["evidence"],
            "mathematical_scorecard": bundle["scorecard"],
            "remediation_tasks": bundle["tasks"],
            "verification_runs": bundle.get("verification_runs") or [],
            "internal_link_graph": bundle.get("link_graph"),
            "legacy_sections": bundle.get("legacy_sections") or {},
            "methodology_version": (bundle["scorecard"] or {}).get("methodology_version", "dristik_seo_v3.0"),
            "executive_summary_finding_count": len(bundle["findings"]),
        }
        html_out, qa_rep, sha_hash = await asyncio.to_thread(
            enterprise_pdf_engine.publish_with_qa_gate,
            assessment=bundle["assessment"],
            report_data=report_data,
            profile=profile,
        )
        if not qa_rep.is_certified and format.lower() == "pdf":
            raise HTTPException(
                status_code=422,
                detail=f"Enterprise SEO QA Gate blocked PDF publication: {qa_rep.blocking_reasons}",
            )
        if format.lower() == "pdf":
            pdf_bytes = await enterprise_pdf_engine.render_pdf_bytes(html_out)
            if not pdf_bytes:
                raise HTTPException(status_code=503, detail="PDF rendering engine is currently unavailable.")
            disposition = "attachment" if download else "inline"
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'{disposition}; filename="{domain_clean}_{_filename_part(profile)}_seo_book.pdf"',
                    "X-Dristik-Integrity-SHA256": sha_hash,
                    "X-Dristik-QA-Status": qa_rep.status,
                },
            )
        return Response(
            content=html_out,
            media_type="text/html",
            headers={"X-Dristik-Integrity-SHA256": sha_hash, "X-Dristik-QA-Status": qa_rep.status},
        )

    from app.seo.reporting.canonical_seo_pdf_bridge import enrich_report_for_pdf
    report = await asyncio.to_thread(
        enrich_report_for_pdf,
        report,
        org_id=getattr(user, "org_id", None),
        workspace_id=getattr(run, "workspace_id", None),
    )

    from app.seo.reporting import seo_report_generator
    from app.seo.reporting import seo_audit_book_renderer

    if format.lower() == "json":
        return await asyncio.to_thread(seo_report_generator.render_json_report, report)

    if template.lower() == "classic":
        if format.lower() in ("print", "print_html"):
            print_html = await asyncio.to_thread(seo_report_generator.render_print_html_report, report)
            return Response(content=print_html, media_type="text/html")
        if format.lower() == "pdf":
            domain_clean = _filename_part(report.domain, "website")
            disposition = "attachment" if download else "inline"
            pdf_bytes = await seo_report_generator.render_book_pdf(report)
            if not pdf_bytes:
                raise HTTPException(
                    status_code=503,
                    detail="PDF rendering engine is currently unavailable or timed out. "
                           "You can open the report with ?format=print and select 'Print / Save as PDF' in your browser.",
                )
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'{disposition}; filename="{domain_clean}_seo_audit.pdf"'},
            )
        html_content = await asyncio.to_thread(seo_report_generator.render_html_report, report)
        return Response(content=html_content, media_type="text/html")

    # Master Book template (default)
    if format.lower() in ("print", "print_html", "html", "book"):
        book_html = await asyncio.to_thread(seo_audit_book_renderer.render_html_report, report)
        return Response(content=book_html, media_type="text/html")

    if format.lower() == "pdf":
        domain_clean = _filename_part(report.domain, "website")
        disposition = "attachment" if download else "inline"
        pdf_bytes = None if regenerate else _read_cached_book_pdf(analysis_id, f"legacy_seo_{_report_version(report)}")
        if not pdf_bytes:
            # Primary enterprise renderer: dedicated SEO Audit Book
            pdf_bytes = await seo_audit_book_renderer.render_book_pdf(report)
            if pdf_bytes:
                _write_cached_book_pdf(analysis_id, f"legacy_seo_{_report_version(report)}", pdf_bytes)
        if not pdf_bytes:
            raise HTTPException(
                status_code=503,
                detail="PDF rendering engine is currently unavailable or timed out. "
                       "You can open the report with ?format=print and select 'Print / Save as PDF' in your browser.",
            )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{domain_clean}_master_seo_audit_book.pdf"'},
        )

    book_html = await asyncio.to_thread(seo_audit_book_renderer.render_html_report, report)
    return Response(content=book_html, media_type="text/html")


@router.get("/{analysis_id}/deliverables")
def get_audit_deliverables(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Returns the complete 7 Core Deliverables (A through G) for Dristik AI
    2026 Master Standard:
    - Deliverable A: Chapter Investigation Matrix (DiagnosticCoverageMatrix)
    - Deliverable B: Evidence Register (ClaimLedger & Evidence Ledger)
    - Deliverable C: Deep Chapter Analysis (20-Chapter Master Output references)
    - Deliverable D: Reconciliation Report (ConsistencyAuditReport)
    - Deliverable E: Prioritised Remediation Backlog (P0-P3 Roadmap & Tracker)
    - Deliverable F: Audit Reliability Report (Confidence, Coverage, Quality Gates)
    - Deliverable G: Engineering Gap Report (Unmeasured Capabilities & Disclosures)
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.seo.reporting import seo_report_generator
    json_rep = seo_report_generator.render_json_report(report)
    return {
        "analysis_id": analysis_id,
        "domain": report.domain,
        "generated_at": report.generated_at,
        "certification_status": getattr(report, "certification_status", None) or "NOT_ASSESSED",
        "deliverables": json_rep.get("deliverables", {}),
    }


_REGISTER_CACHE: OrderedDict[str, Any] = OrderedDict()
_REGISTER_CACHE_MAX = 64


def _lru_get(cache: OrderedDict, key: str) -> Any:
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    return None


def _lru_set(cache: OrderedDict, key: str, value: Any, maxsize: int) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > maxsize:
        cache.popitem(last=False)


def _issue_register_for(analysis_id: str, user: UserIdentity) -> Any:
    """Book data (with its issue register) for a run, cached per report object."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    key = f"{analysis_id}:{id(report)}:{getattr(report, 'generated_at', '')}"
    hit = _lru_get(_REGISTER_CACHE, key)
    if hit is None:
        from app.reports.books.data import build_book_data

        hit = build_book_data(report, embed_screens=False)
        for k in [k for k in _REGISTER_CACHE if k.startswith(f"{analysis_id}:")]:
            _REGISTER_CACHE.pop(k, None)
        _lru_set(_REGISTER_CACHE, key, hit, _REGISTER_CACHE_MAX)
    return hit


@router.get("/{analysis_id}/issue-register")
async def get_issue_register(
    analysis_id: str,
    pillar: Optional[str] = None,
    tier: Optional[str] = None,
    template: Optional[str] = None,
    source: Optional[str] = None,
    q: Optional[str] = None,
    include_linked: bool = True,
    offset: int = 0,
    limit: int = 50,
    instance_limit: int = 50,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Complete issue register: every measured issue with its evidence and affected URLs.

    The same data the five audit books print in Appendix F–J, filterable and paginated
    (the PDF caps URLs per issue; this endpoint does not).
    """
    from dataclasses import asdict

    from app.reports.books.data import PILLAR_NAMES, PILLARS
    from app.reports.books.issue_register import TIER_LABEL, TIERS, filter_issues, issue_dict

    d = await asyncio.to_thread(_issue_register_for, analysis_id, user)
    reg = d.register
    p = pillar.upper() if pillar else None
    if p and p not in PILLARS:
        raise HTTPException(status_code=422, detail=f"pillar must be one of {', '.join(PILLARS)}")
    if tier and tier.upper() not in TIERS:
        raise HTTPException(status_code=422, detail=f"tier must be one of {', '.join(TIERS)}")
    rows = filter_issues(reg.issues, pillar=p, tier=tier, template=template, source=source, q=q)
    if not include_linked:
        rows = [i for i in rows if not i.finding_ref]
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    templates = sorted({k for i in reg.for_pillar(p) for k in i.templates})
    sources = sorted({s_.strip() for i in reg.for_pillar(p) for s_ in i.source.split("+")})
    return {
        "analysis_id": analysis_id,
        "domain": d.domain,
        "pillar": p,
        "tiers": [{"key": t, "label": TIER_LABEL[t]} for t in TIERS],
        "summary": {
            "tier_counts": {k or "ALL": reg.tier_counts(k) for k in ([None] + list(PILLARS))},
            "passed": {k or "ALL": len(reg.passed_for(k)) for k in ([None] + list(PILLARS))},
            "not_tested": {k or "ALL": len(reg.not_tested_for(k)) for k in ([None] + list(PILLARS))},
            "hypotheses": {k or "ALL": len(reg.hypotheses_for(k)) for k in ([None] + list(PILLARS))},
            "pillar_names": PILLAR_NAMES,
        },
        "filters": {"templates": templates, "sources": sources},
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "issues": [_capped_issue(issue_dict(i), max(0, min(instance_limit, 1000))) for i in rows[offset: offset + limit]],
        "passed": [asdict(x) for x in reg.passed_for(p)],
        "not_tested": [asdict(x) for x in reg.not_tested_for(p)],
        "hypotheses": [asdict(x) for x in reg.hypotheses_for(p)],
        "business_context": [
            {"id": f.display_id, "title": f.title, "suggestion": f.action, "basis": f.confidence_label, "source_id": f.source_id}
            for f in d.business_context
        ] if not p or p in ("GEO", "CRO") else [],
        "recon": [dict(asdict(r), balanced=r.balanced) for r in reg.recon],
        "coverage": reg.coverage,
        "answer_quality": _answer_quality_rows(d.report) if not p or p in ("AEO", "GEO") else [],
        "growth_opportunities": _growth_rows(d.report) if not p or p in ("CRO", "SEO") else [],
    }


def _answer_quality_rows(report: Any) -> list:
    """AI-evaluated buyer queries (ai_search_matrix joined with commercial_evaluations), as the AEO book prints them."""
    from app.reports.books.data import clean, g

    comm = {clean(g(c, "buyer_query")).lower(): c for c in (g(report, "commercial_evaluations", []) or [])}
    rows = []
    for q in (g(report, "ai_search_matrix", []) or []) or list(comm.values()):
        query = clean(g(q, "query") or g(q, "buyer_query"))
        c = comm.get(query.lower(), {})
        rows.append({
            "query": query,
            "question_type": clean(g(q, "question_type") or g(c, "question_title")),
            "score": g(q, "score", g(c, "before_score")),
            "after_score": g(q, "after_score", g(c, "after_score")),
            "citation_probability": g(q, "citation_probability"),
            "detected_answer": clean(g(q, "detected_answer") or g(c, "before_answer"), 600),
            "suggested_answer": clean(g(q, "after_answer") or g(c, "after_answer"), 600),
            "evidence_snippet": clean(g(q, "evidence_snippet") or g(c, "evidence_snippet"), 400),
            "gap_analysis": clean(g(q, "gap_analysis") or g(c, "gap_analysis"), 600),
            "is_ai": True,
        })
    return rows


def _growth_rows(report: Any) -> list:
    from app.reports.books.data import clean, g, human
    from app.reports.books.render import _PLACEHOLDER_OPP

    return [{
        "id": str(g(o, "id", "")), "title": clean(g(o, "title")), "description": clean(g(o, "description"), 400),
        "strategic_value": human(g(o, "strategic_value")), "effort": human(g(o, "effort_level")),
        "expected_impact": clean(g(o, "expected_impact"), 300), "action_plan": clean(g(o, "action_plan"), 400),
    } for o in (g(report, "growth_opportunities", []) or []) if not _PLACEHOLDER_OPP.search(str(g(o, "title", "")))]


def _capped_issue(d: Dict[str, Any], cap: int) -> Dict[str, Any]:
    d["instance_total"] = len(d.get("instances") or [])
    d["instances"] = (d.get("instances") or [])[:cap]
    return d


@router.get("/{analysis_id}/issue-register/issues/{issue_id}")
async def get_issue_register_item(
    analysis_id: str,
    issue_id: str,
    offset: int = 0,
    limit: int = 500,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """One register issue with its affected URLs paginated (no PDF cap)."""
    from app.reports.books.issue_register import issue_dict

    d = await asyncio.to_thread(_issue_register_for, analysis_id, user)
    hit = next((i for i in d.register.issues if i.iid.lower() == issue_id.lower()), None)
    if hit is None:
        raise HTTPException(status_code=404, detail=f"Issue {issue_id} is not in the register for this audit.")
    out = issue_dict(hit)
    offset = max(0, offset)
    limit = max(1, min(limit, 2000))
    out["instance_total"] = len(hit.instances)
    out["instances"] = out["instances"][offset: offset + limit]
    out["offset"], out["limit"] = offset, limit
    return out


@router.get("/{analysis_id}/export/issue-register.csv")
async def export_issue_register_csv(
    analysis_id: str,
    pillar: Optional[str] = None,
    user: UserIdentity = Depends(get_current_user),
):
    """One row per affected URL per issue (no caps): the full list behind Appendix F."""
    import io

    from app.reports.books.issue_register import TIER_LABEL
    from app.domain.csv_export import SafeCsvWriter

    d = await asyncio.to_thread(_issue_register_for, analysis_id, user)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["issue_id", "severity", "pillar", "also_affects", "title", "source", "evidence_refs", "linked_finding",
                "url_count", "url", "template", "measured_detail", "selector", "observed", "expected", "fix", "analysis", "analysis_is_ai"])
    from app.reports.books.issue_register import template_kind

    for i in d.register.for_pillar(pillar.upper() if pillar else None):
        base = [i.iid, TIER_LABEL[i.tier], i.pillar, " ".join(i.pillars), i.title, i.source, " ".join(i.source_refs), i.finding_ref, i.url_count]
        tail = [i.observed, i.expected, i.fix, i.analysis, "yes" if i.analysis_is_ai else "no"]
        if not i.instances:
            w.writerow(base + ["", "", "", ""] + tail)
        for x in i.instances:
            w.writerow(base + [x.path, "Site-wide" if x.path == "site" else template_kind(x.path), x.detail, x.selector] + tail)
    domain_clean = _filename_part(d.domain, "website")
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{domain_clean}_issue_register{"_" + _filename_part(pillar.lower()) if pillar else ""}.csv"'},
    )


@router.get("/{analysis_id}/export/urls.csv")
def export_urls_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports full URL-level crawl dataset in CSV format.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_urls_csv

    csv_data = generate_urls_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_urls.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/export/remediation-tracker.csv")
def export_remediation_tracker_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports comprehensive Remediation Tracker CSV with all 14 finding fields,
    ownership, priority, and 'Fixed vs Verified' lifecycle states.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_remediation_tracker_csv

    csv_data = generate_remediation_tracker_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_remediation_tracker.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/geo-report")
async def get_complete_geo_report(
    analysis_id: str,
    format: str = "html",
    template: str = "book",
    download: bool = False,
    regenerate: bool = False,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Renders the dedicated, complete 20-Section GEO Master Audit and AI Citability Report.
    format='html': returns modern responsive standalone HTML report with sticky 20-section navigation.
    format='json': returns structured 20-section JSON payload.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    if template.lower() != "legacy" and format.lower() in _BOOK_FORMATS:
        return await _render_dristik_book(analysis_id, report, "geo", "GEO", format, download, regenerate)

    from app.geo.reporting.geo_report_generator import geo_report_generator

    if format.lower() == "json":
        return await asyncio.to_thread(geo_report_generator.render_json_report, report)

    if format.lower() in ("print", "print_html"):
        from app.reports.adaptive_audit_book import render_adaptive_audit_book_html
        return Response(content=await asyncio.to_thread(render_adaptive_audit_book_html, report, report_type="GEO"), media_type="text/html")

    if format.lower() == "pdf":
        pdf_bytes = None if regenerate else _read_cached_book_pdf(analysis_id, f"legacy_geo_{_report_version(report)}")
        if not pdf_bytes:
            from app.reports.adaptive_audit_book import render_adaptive_audit_book_pdf
            pdf_bytes, qa = await render_adaptive_audit_book_pdf(report, report_type="GEO")
            if pdf_bytes:
                _write_cached_book_pdf(analysis_id, f"legacy_geo_{_report_version(report)}", pdf_bytes)
        if not pdf_bytes:
            raise HTTPException(status_code=503, detail="PDF rendering engine is currently unavailable.")
        domain_clean = _filename_part(report.domain, "website")
        disposition = "attachment" if download else "inline"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{domain_clean}_geo_audit_book.pdf"'},
        )

    html_content = await asyncio.to_thread(geo_report_generator.render_html_report, report)
    return Response(content=html_content, media_type="text/html")


@router.get("/{analysis_id}/export/geo-remediation-tracker.csv")
def export_geo_remediation_tracker_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports comprehensive GEO Remediation Tracker CSV formatted to the 14-field
    Generative Engine Optimization issue schema.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_geo_remediation_csv

    csv_data = generate_geo_remediation_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_geo_remediation_tracker.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/aeo-report")
async def get_complete_aeo_report(
    analysis_id: str,
    format: str = "html",
    template: str = "book",
    download: bool = False,
    regenerate: bool = False,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Renders the dedicated, complete 20-Section AEO Master Audit and Answer Engine Optimization Report.
    format='html': returns modern responsive standalone HTML report with sticky 20-section navigation.
    format='json': returns structured 20-section JSON payload.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    if template.lower() != "legacy" and format.lower() in _BOOK_FORMATS:
        return await _render_dristik_book(analysis_id, report, "aeo", "AEO", format, download, regenerate)

    from app.aeo.reporting import aeo_report_generator

    if format.lower() == "json":
        return await asyncio.to_thread(aeo_report_generator.render_json_report, report)

    if format.lower() in ("print", "print_html"):
        from app.reports.adaptive_audit_book import render_adaptive_audit_book_html
        return Response(content=await asyncio.to_thread(render_adaptive_audit_book_html, report, report_type="AEO"), media_type="text/html")

    if format.lower() == "pdf":
        pdf_bytes = None if regenerate else _read_cached_book_pdf(analysis_id, f"legacy_aeo_{_report_version(report)}")
        if not pdf_bytes:
            from app.reports.adaptive_audit_book import render_adaptive_audit_book_pdf
            pdf_bytes, qa = await render_adaptive_audit_book_pdf(report, report_type="AEO")
            if pdf_bytes:
                _write_cached_book_pdf(analysis_id, f"legacy_aeo_{_report_version(report)}", pdf_bytes)
        if not pdf_bytes:
            raise HTTPException(status_code=503, detail="PDF rendering engine is currently unavailable.")
        domain_clean = _filename_part(report.domain, "website")
        disposition = "attachment" if download else "inline"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{domain_clean}_aeo_audit_book.pdf"'},
        )

    html_content = await asyncio.to_thread(aeo_report_generator.render_html_report, report)
    return Response(content=html_content, media_type="text/html")


@router.get("/{analysis_id}/cro-report")
async def get_complete_cro_report(
    analysis_id: str,
    format: str = "html",
    template: str = "book",
    download: bool = False,
    regenerate: bool = False,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Renders the 55-section CRO audit.
    format='html' returns the report. format='json' returns the same evidence payload.
    The report is rebuilt from the stored crawl when pages are still on the sealed report.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    if template.lower() != "legacy" and format.lower() in _BOOK_FORMATS:
        return await _render_dristik_book(analysis_id, report, "cro", "CRO", format, download, regenerate)

    from app.cro import build_from_executive_report, cro_report_generator

    intel = await asyncio.to_thread(build_from_executive_report, report)
    kwargs = {
        "domain": report.domain or "",
        "website_url": report.website_url or "",
        "generated_at": report.generated_at or "",
        "analysis_id": analysis_id,
    }
    if format.lower() == "json":
        return await asyncio.to_thread(cro_report_generator.render_json_report, intel, **kwargs)

    if format.lower() in ("print", "print_html", "pdf"):
        from app.reports.adaptive_audit_book import (
            render_adaptive_audit_book_html,
            render_adaptive_audit_book_pdf,
        )

        if format.lower() != "pdf":
            return Response(content=await asyncio.to_thread(render_adaptive_audit_book_html, report, report_type="CRO"), media_type="text/html")
        pdf_bytes = None if regenerate else _read_cached_book_pdf(analysis_id, f"legacy_cro_{_report_version(report)}")
        if not pdf_bytes:
            pdf_bytes, qa = await render_adaptive_audit_book_pdf(report, report_type="CRO")
            if not pdf_bytes:
                raise HTTPException(
                    status_code=503,
                    detail="PDF rendering engine is currently unavailable. Open the report with ?format=print and use 'Print / Save as PDF'.",
                )
            _write_cached_book_pdf(analysis_id, f"legacy_cro_{_report_version(report)}", pdf_bytes)
        domain_clean = _filename_part(report.domain, "website")
        disposition = "attachment" if download else "inline"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{domain_clean}_cro_audit_book.pdf"'},
        )

    html_content = await asyncio.to_thread(cro_report_generator.render_html_report, intel, **kwargs)
    return Response(content=html_content, media_type="text/html")


@router.get("/{analysis_id}/export/aeo-remediation-tracker.csv")
def export_aeo_remediation_tracker_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports comprehensive AEO Remediation Tracker CSV formatted to the 14-field
    Answer Engine Optimization issue schema with verification acceptance criteria.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_aeo_remediation_csv

    csv_data = generate_aeo_remediation_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_aeo_remediation_tracker.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/export/aeo-question-dataset.csv")
def export_aeo_question_dataset_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports Deliverable B: Question-to-Page Evidence Dataset in CSV format,
    mapping target user queries to pages, status, and verified answer passages.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_aeo_question_dataset_csv

    csv_data = generate_aeo_question_dataset_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_aeo_question_dataset.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/export/aeo-live-benchmark.csv")
def export_aeo_live_benchmark_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports Appendix E: Live Benchmark Dataset in CSV format,
    capturing tested engine queries, mentions, recommendations, citations, and status.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_aeo_live_benchmark_csv

    csv_data = generate_aeo_live_benchmark_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_aeo_live_benchmark.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/export/aeo-brand-facts.csv")
def export_aeo_brand_facts_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports Appendix G: Brand Facts Registry in CSV format,
    maintaining verified canonical business claims, pricing, and specs.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_aeo_brand_facts_csv

    csv_data = generate_aeo_brand_facts_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_aeo_brand_facts.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/{analysis_id}/export/aeo-evidence-ledger.csv")
def export_aeo_evidence_ledger_csv(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Exports Appendix M: Complete Evidence Ledger in CSV format,
    providing immutable audit provenance for all findings and assertions.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.export_service import generate_aeo_evidence_ledger_csv

    csv_data = generate_aeo_evidence_ledger_csv(report)
    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_aeo_evidence_ledger.csv"

    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


async def _html_to_pdf_response(html_content: str, filename: str, disposition: str = "inline") -> Response:
    """Renders HTML to a real PDF; raises 503 rather than silently returning HTML."""
    from app.crawl.browser import BrowserRenderService

    pdf_bytes = await BrowserRenderService.render_pdf(html_content)
    if not pdf_bytes:
        raise HTTPException(
            status_code=503,
            detail="PDF rendering engine is currently unavailable or timed out. "
                   "You can open the report with ?format=print and select 'Print / Save as PDF' in your browser.",
        )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


_SECTION_PDF_CACHE: OrderedDict[str, bytes] = OrderedDict()
_SECTION_PDF_CACHE_MAX = 32


@router.get("/{analysis_id}/sections/{section_key}/pdf")
async def get_section_pdf_report(
    analysis_id: str,
    section_key: str,
    format: str = "pdf",
    download: bool = False,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Renders the dedicated report for a specific section (crawl, seo, geo, aeo, cro, competitors).
    format='pdf' (default): real application/pdf rendered by headless Chromium.
    format='html': the print-ready HTML preview.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.reports.snapshot_provenance import format_audit_execution_metadata
    snap = format_audit_execution_metadata(report)

    if section_key.lower() == "seo":
        from app.seo.reporting.canonical_seo_pdf_bridge import enrich_report_for_pdf
        report = await asyncio.to_thread(
            enrich_report_for_pdf,
            report,
            org_id=getattr(user, "org_id", None),
            workspace_id=getattr(run, "workspace_id", None),
        )

    from app.reports.section_exports import section_report_generator
    html_content = await asyncio.to_thread(section_report_generator.render_section_html, report, section_key)
    if format.lower() == "html":
        return Response(content=html_content, media_type="text/html")

    domain_clean = _filename_part(snap.domain, "website")
    section_name = _filename_part(section_key.lower(), "section")
    disposition = "attachment" if download else "inline"
    cache_key = (
        f"{analysis_id}:{snap.report_ref}:{snap.snapshot_digest}:"
        f"{snap.execution_timestamp}:{section_key.lower()}:{snap.total_findings_count}"
    )
    filename = f"{domain_clean}_{section_name}_audit_book.pdf" if section_key.lower() in ("seo", "cro", "geo", "aeo") else f"{domain_clean}_{section_name}_audit.pdf"

    cached_pdf = _lru_get(_SECTION_PDF_CACHE, cache_key)
    if cached_pdf is not None:
        return Response(
            content=cached_pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
        )

    if section_key.lower() == "seo":
        from app.seo.reporting import seo_audit_book_renderer
        pdf_bytes = await seo_audit_book_renderer.render_book_pdf(report)
        if not pdf_bytes:
            raise HTTPException(
                status_code=503,
                detail="PDF rendering engine is currently unavailable or timed out. "
                       "You can open the report with ?format=print and select 'Print / Save as PDF' in your browser.",
            )
        _lru_set(_SECTION_PDF_CACHE, cache_key, pdf_bytes, _SECTION_PDF_CACHE_MAX)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
        )

    if section_key.lower() in ("geo", "aeo", "cro"):
        from app.reports.adaptive_audit_book import render_adaptive_audit_book_pdf
        pdf_bytes, _qa = await render_adaptive_audit_book_pdf(report, report_type=section_key.upper())
        if pdf_bytes:
            _lru_set(_SECTION_PDF_CACHE, cache_key, pdf_bytes, _SECTION_PDF_CACHE_MAX)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
            )

    resp = await _html_to_pdf_response(html_content, filename, disposition=disposition)
    if resp.body:
        _lru_set(_SECTION_PDF_CACHE, cache_key, resp.body, _SECTION_PDF_CACHE_MAX)
    return resp



@router.get("/{analysis_id}/sections/{section_key}/pptx")
def get_section_pptx_deck(
    analysis_id: str,
    section_key: str,
    mode: str = "standard",
    user: UserIdentity = Depends(get_current_user)
):
    """
    Generates and streams the dedicated PowerPoint (.pptx) presentation deck for a specific section:
    crawl, seo, geo, aeo, cro, or competitors.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    from app.agents.deck.coordinator import generate_section_pptx_deck
    pptx_bytes, blueprint = generate_section_pptx_deck(report, section_key, mode=mode)

    domain_clean = _filename_part(report.domain, "website")
    filename = f"{domain_clean}_{_filename_part(section_key.lower(), 'section')}_audit_deck.pptx"
    doc_narr = (getattr(report, "document_narratives", None) or {}).get(f"{section_key.lower()}_ppt") or {}
    narr_mode = str(doc_narr.get("narrative_mode") or getattr(report, "narrative_mode", "deterministic_fallback"))

    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Dristik-Slide-Count": str(blueprint.total_slides),
            "X-Dristik-Section": _filename_part(section_key, "section"),
            "X-Dristik-Narrative-Mode": narr_mode,
        }
    )


@router.get("/{analysis_id}/audit-book")
async def get_adaptive_audit_book(
    analysis_id: str,
    format: str = "html",
    profile: Optional[str] = None,
    title: Optional[str] = None,
    subtitle: Optional[str] = None,
    classification: Optional[str] = None,
    download: bool = False,
    regenerate: bool = False,
    user: UserIdentity = Depends(get_current_user),
):
    """
    Renders the publication-ready, typeset adaptive digital audit book HTML/PDF
    matching the detected or requested report family (COMPLETE, SEO, GEO, AEO, CRO, COMPETITOR, HYBRID, CUSTOM).

    format='html': returns standalone A4 publication HTML with CSS Paged Media rules,
                   dedicated cover page, front matter, TOC leader dots, evidence-status disclosures, and limitations.
    format='json': returns publication manifest and dynamic pagination layout.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="Executive report not yet synthesized for this analysis run.")
    if getattr(report, "certification_status", "") == "QA_FAILED":
        raise HTTPException(
            status_code=422,
            detail="Report publication blocked by Publication Quality Gate failures. Evidence integrity checks must pass before release."
        )

    custom_front = any([title, subtitle, classification])
    fam_req = (profile or "COMPLETE").upper()
    if not custom_front and fam_req in ("COMPLETE", "SEO", "GEO", "AEO", "CRO") and format.lower() in _BOOK_FORMATS:
        key = "master" if fam_req == "COMPLETE" else fam_req.lower()
        return await _render_dristik_book(analysis_id, report, key, fam_req, format, download, regenerate)

    from app.reports.adaptive_audit_book import (
        detect_report_family,
        build_publication_manifest,
        compute_toc_pagination,
        render_adaptive_audit_book_html,
    )

    family = detect_report_family(report, profile)
    manifest = build_publication_manifest(
        report,
        family,
        title_override=title,
        subtitle_override=subtitle,
        classification_override=classification,
    )
    pagination = compute_toc_pagination(manifest)

    if format.lower() == "json":
        return {
            "analysis_id": analysis_id,
            "family": family,
            "manifest": manifest,
            "pagination": pagination,
            "status": "READY",
        }

    html_content = await asyncio.to_thread(
        render_adaptive_audit_book_html,
        report,
        report_type=profile,
        title_override=title,
        subtitle_override=subtitle,
        classification=classification,
    )

    if format.lower() == "pdf":
        domain_clean = _filename_part(report.domain, "website")
        # Keyed by the detected family, not the raw query value: any profile string used to add a file.
        cache_key = f"master_{family.lower()}_{_report_version(report)}"
        use_cache = not any([title, subtitle, classification]) and not regenerate
        pdf_bytes = _read_cached_book_pdf(analysis_id, cache_key) if use_cache else None
        qa_headers: Dict[str, str] = {}
        if not pdf_bytes:
            from app.reports.adaptive_audit_book import render_adaptive_audit_book_pdf
            pdf_bytes, qa_report = await render_adaptive_audit_book_pdf(
                report,
                report_type=profile,
                title_override=title,
                subtitle_override=subtitle,
                classification=classification,
            )
            if pdf_bytes and not any([title, subtitle, classification]):
                _write_cached_book_pdf(analysis_id, cache_key, pdf_bytes)
            if qa_report is not None:
                qa_headers = {
                    "X-Dristik-QA-Valid": str(qa_report.is_valid),
                    "X-Dristik-QA-Passed": str(len(qa_report.passed_checks)),
                }
        if not pdf_bytes:
            raise HTTPException(
                status_code=503,
                detail="PDF rendering engine is currently unavailable or timed out. "
                       "You can open the report with ?format=print and select 'Print / Save as PDF' in your browser.",
            )
        disposition = "attachment" if download else "inline"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'{disposition}; filename="{domain_clean}_{family.lower()}_audit_book.pdf"',
                **qa_headers,
            },
        )

    return Response(
        content=html_content,
        media_type="text/html",
        headers={
            "X-Dristik-Report-Family": family,
            "X-Dristik-Total-Pages": str(pagination.get("closing_page", 1)),
        },
    )


@router.get("/{analysis_id}/books")
def list_five_main_books(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Unified catalog of the 5 main pipeline PDFs (Master, SEO, GEO, AEO, CRO)
    with exact readiness status, exact blocking/unavailability reasons,
    disk cache metadata, and inline preview + attachment download URLs.
    """
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    run_status = getattr(getattr(run, "status", None), "value", getattr(run, "status", None)) or "unknown"
    domain = getattr(report, "domain", None) or getattr(run, "website_url", None) or ""
    cert_status = getattr(report, "certification_status", None) if report else None

    global_block_reason: Optional[str] = None
    if not report:
        global_block_reason = f"Executive report not yet synthesized (audit status: {run_status})."
    elif cert_status == "QA_FAILED":
        gate_reasons = (
            getattr(report, "publication_blocking_reasons", None)
            or getattr(report, "qa_failure_reasons", None)
            or getattr(report, "publication_gate_failures", None)
            or getattr(report, "withheld_sections", None)
        )
        if isinstance(gate_reasons, (list, tuple)) and gate_reasons:
            global_block_reason = "Publication Quality Gate failed: " + "; ".join(str(x) for x in gate_reasons[:5])
        else:
            global_block_reason = "Report publication blocked by Publication Quality Gate (certification_status=QA_FAILED)."

    specs = [
        ("master", "Master Audit Book", "COMPLETE", f"/api/v1/reports/{analysis_id}/audit-book"),
        ("seo", "SEO Technical & Content Book", "SEO", f"/api/v1/reports/{analysis_id}/seo-report"),
        ("geo", "GEO AI Visibility Book", "GEO", f"/api/v1/reports/{analysis_id}/geo-report"),
        ("aeo", "AEO Answer Engine Book", "AEO", f"/api/v1/reports/{analysis_id}/aeo-report"),
        ("cro", "CRO Conversion Optimization Book", "CRO", f"/api/v1/reports/{analysis_id}/cro-report"),
    ]

    books = []
    for key, title_text, pillar, base_url in specs:
        cached_files = _versioned_books(analysis_id, key)
        cached = bool(cached_files)
        size_bytes = cached_files[0].stat().st_size if cached else None
        status_val = "ready" if not global_block_reason else "blocked"
        reason_val = global_block_reason

        books.append({
            "key": key,
            "title": title_text,
            "pillar": pillar,
            "status": status_val,
            "reason": reason_val,
            "cached_on_disk": cached,
            "file_size_bytes": size_bytes,
            "preview_url": f"{base_url}?format=pdf&download=false",
            "download_url": f"{base_url}?format=pdf&download=true",
            "regenerate_url": f"{base_url}?format=pdf&download=false&regenerate=true",
            "html_url": f"{base_url}?format=html",
            "json_url": f"{base_url}?format=json",
        })

    return {
        "analysis_id": analysis_id,
        "domain": domain,
        "audit_status": run_status,
        "certification_status": cert_status or "NOT_ASSESSED",
        "books": books,
        "extras": {
            "executive_deck_pptx": f"/api/v1/reports/{analysis_id}/deck.pptx",
            "executive_deck_html": f"/api/v1/reports/{analysis_id}/executive-deck",
            "deliverables_json": f"/api/v1/reports/{analysis_id}/deliverables",
            "issue_register": f"/api/v1/reports/{analysis_id}/issue-register",
            "csv_exports": {
                "issue_register": f"/api/v1/reports/{analysis_id}/export/issue-register.csv",
                "urls": f"/api/v1/reports/{analysis_id}/export/urls.csv",
                "seo_remediation": f"/api/v1/reports/{analysis_id}/export/remediation-tracker.csv",
                "geo_remediation": f"/api/v1/reports/{analysis_id}/export/geo-remediation-tracker.csv",
                "aeo_remediation": f"/api/v1/reports/{analysis_id}/export/aeo-remediation-tracker.csv",
                "aeo_questions": f"/api/v1/reports/{analysis_id}/export/aeo-question-dataset.csv",
                "aeo_benchmark": f"/api/v1/reports/{analysis_id}/export/aeo-live-benchmark.csv",
                "aeo_brand_facts": f"/api/v1/reports/{analysis_id}/export/aeo-brand-facts.csv",
                "aeo_evidence": f"/api/v1/reports/{analysis_id}/export/aeo-evidence-ledger.csv",
            },
        },
    }

