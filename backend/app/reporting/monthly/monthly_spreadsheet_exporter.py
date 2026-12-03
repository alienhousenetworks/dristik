"""CSV and multi-tab XLSX exporter matching the SEOJuice Monthly SEO Report Template."""
from __future__ import annotations

import csv
import io
from typing import List, Optional, Tuple

from app.reporting.monthly.monthly_models import MonthlySeoReportData, PeriodMetric


def _status_label(pct: Optional[float], lower_is_better: bool = False) -> str:
    if pct is None:
        return "No baseline"
    improved = (pct <= 0) if lower_is_better else (pct >= 0)
    if abs(pct) < 1.0:
        return "Flat"
    return "Improved" if improved else "Regressed"


def _metric_row(name: str, m: PeriodMetric, lower_is_better: bool = False) -> List[object]:
    curr = m.current if m.current is not None else ""
    prev = m.previous if m.previous is not None else ""
    delta = m.mom_delta if m.mom_delta is not None else ""
    pct = f"{m.mom_pct:+.1f}%" if m.mom_pct is not None else ""
    return [name, curr, prev, delta, pct, _status_label(m.mom_pct, lower_is_better)]


class MonthlySpreadsheetExporter:
    """Exports MonthlySeoReportData to CSV (stdlib) or multi-tab XLSX (if openpyxl is installed)."""

    @classmethod
    def export_csv(cls, d: MonthlySeoReportData) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)

        # Cover / Metadata
        w.writerow(["", "SEO Report", ""])
        w.writerow(["", f"Prepared by {d.brand.prepared_by}", ""])
        w.writerow([])
        w.writerow(["", "Report metadata", ""])
        w.writerow(["", "Site / client", d.brand.client_domain or d.domain])
        w.writerow(["", "Reporting period", d.period_label])
        w.writerow(["", "Date prepared", d.date_prepared])
        w.writerow(["", "Prepared by", d.brand.prepared_by])
        w.writerow(["", "Next report due", d.next_report_due])
        w.writerow([])
        w.writerow(["", "Headline (1 sentence)", ""])
        w.writerow(["", d.headline, ""])
        w.writerow([])
        w.writerow(["", "Executive summary (3-5 sentences)", ""])
        w.writerow(["", d.executive_summary, ""])
        w.writerow([])

        # Headline Metrics
        w.writerow(["Headline Metrics (this period vs prev)"])
        w.writerow(["Metric", "This period", "Prev period", "Delta", "% change", "Status"])
        w.writerow(_metric_row("Organic clicks (GSC)", d.organic_clicks))
        w.writerow(_metric_row("Organic impressions (GSC)", d.impressions))
        w.writerow(_metric_row("Avg CTR (GSC)", d.ctr))
        w.writerow(_metric_row("Avg position (GSC)", d.avg_position, lower_is_better=True))
        w.writerow(_metric_row("Sessions (analytics)", d.website_visits))
        w.writerow(["New users", d.new_people if d.new_people is not None else "", "", "", "", ""])
        w.writerow(_metric_row("Bounce rate", d.bounce_rate, lower_is_better=True))
        w.writerow(_metric_row("Avg session duration (sec)", d.avg_session_duration_sec))
        w.writerow(_metric_row("Conversions / leads", d.leads))
        w.writerow([])

        # Top Queries
        w.writerow(["Top Queries (GSC)"])
        w.writerow(["Query", "Clicks", "Impressions", "CTR", "Position", "Notes"])
        for kw in d.top_keywords:
            w.writerow([kw.query, kw.clicks, kw.impressions, round(kw.ctr, 4), round(kw.position, 1), kw.notes])
        w.writerow([])

        # Top Pages
        w.writerow(["Top Pages (GSC)"])
        w.writerow(["Page URL", "Clicks", "Impressions", "CTR", "Position", "Δ clicks MoM", "Action"])
        for pg in d.pages_from_search:
            w.writerow([pg.page, pg.clicks, pg.impressions, round(pg.ctr, 4), round(pg.position, 1), pg.clicks_delta if pg.clicks_delta is not None else "", pg.action])
        w.writerow([])

        # Tracked Keywords
        w.writerow(["Tracked Keywords"])
        w.writerow(["Keyword", "Volume", "Position now", "Position prev", "Δ", "Difficulty", "Target page"])
        for tk in d.rank_tracking.keywords:
            w.writerow([tk.keyword, tk.volume or "", tk.position or "", tk.prev_position or "", tk.delta if tk.delta is not None else "", tk.difficulty or "", tk.ranking_page])
        w.writerow([])

        # Backlinks Delta
        w.writerow(["Backlinks delta"])
        w.writerow(["Referring domain", "Authority (DR)", "New?", "Lost?", "Anchor text"])
        for bl in d.backlinks.delta_rows:
            w.writerow([bl.referring_domain, bl.authority or "", "New" if bl.status == "New" else "", "Lost" if bl.status == "Lost" else "", bl.anchor_text])
        w.writerow([])

        # Technical Health
        w.writerow(["Technical Health (lower is better)"])
        w.writerow(["Check", "This period", "Prev period", "Δ", "Status"])
        for th in d.technical_health_checks:
            delta = round(th.current - th.previous, 2) if (th.current is not None and th.previous is not None) else ""
            pct = ((th.current - th.previous) / abs(th.previous) * 100.0) if (th.current is not None and th.previous) else None
            w.writerow([th.check, th.current if th.current is not None else "", th.previous if th.previous is not None else "", delta, _status_label(pct, th.lower_is_better)])
        w.writerow([])

        # AI Visibility
        w.writerow(["AI Visibility (citations across LLM search)"])
        w.writerow(["Prompt / question", "ChatGPT", "Perplexity", "Google AIO", "Gemini", "Cited URL"])
        for ai in d.ai_visibility:
            w.writerow([ai.prompt, ai.chatgpt, ai.perplexity, ai.google_aio, ai.gemini, ai.cited_url])
        w.writerow([])

        # Wins, Losses, Risks
        w.writerow(["Wins, Losses, Risks"])
        w.writerow(["Type", "What happened", "Owner / next step"])
        for item in d.wins_losses_risks:
            w.writerow([item.item_type, item.what_happened, item.next_step])
        w.writerow([])

        # Next Month Plan
        w.writerow(["Next month plan (prioritized)"])
        w.writerow(["Initiative", "Effort", "Owner"])
        for act in d.priority_actions:
            w.writerow([act.title, act.effort, act.owner])

        return buf.getvalue()

    @classmethod
    def export_xlsx(cls, d: MonthlySeoReportData) -> bytes:
        try:
            import openpyxl  # type: ignore
        except ImportError as exc:
            raise RuntimeError("openpyxl is required for XLSX export. Install openpyxl or use format=csv.") from exc

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Cover"
        ws.append(["Site / client", d.brand.client_domain or d.domain])
        ws.append(["Reporting period", d.period_label])
        ws.append(["Date prepared", d.date_prepared])
        ws.append(["Prepared by", d.brand.prepared_by])
        ws.append(["Headline", d.headline])
        ws.append(["Executive summary", d.executive_summary])

        tabs: List[Tuple[str, List[List[object]]]] = [
            ("Headline Metrics", [
                ["Metric", "This period", "Prev period", "Delta", "% change", "Status"],
                _metric_row("Organic clicks (GSC)", d.organic_clicks),
                _metric_row("Organic impressions (GSC)", d.impressions),
                _metric_row("Avg CTR (GSC)", d.ctr),
                _metric_row("Avg position (GSC)", d.avg_position, lower_is_better=True),
                _metric_row("Sessions (analytics)", d.website_visits),
                _metric_row("Bounce rate", d.bounce_rate, lower_is_better=True),
                _metric_row("Avg session duration (sec)", d.avg_session_duration_sec),
                _metric_row("Conversions / leads", d.leads),
            ]),
            ("Top Queries", [["Query", "Clicks", "Impressions", "CTR", "Position", "Notes"]] + [
                [k.query, k.clicks, k.impressions, round(k.ctr, 4), round(k.position, 1), k.notes] for k in d.top_keywords
            ]),
            ("Top Pages", [["Page URL", "Clicks", "Impressions", "CTR", "Position", "Δ clicks MoM", "Action"]] + [
                [p.page, p.clicks, p.impressions, round(p.ctr, 4), round(p.position, 1), p.clicks_delta or "", p.action] for p in d.pages_from_search
            ]),
            ("Tracked Keywords", [["Keyword", "Volume", "Position now", "Position prev", "Δ", "Difficulty", "Target page"]] + [
                [k.keyword, k.volume or "", k.position or "", k.prev_position or "", k.delta or "", k.difficulty or "", k.ranking_page] for k in d.rank_tracking.keywords
            ]),
            ("Backlinks Delta", [["Referring domain", "Authority (DR)", "New?", "Lost?", "Anchor text"]] + [
                [b.referring_domain, b.authority or "", "New" if b.status == "New" else "", "Lost" if b.status == "Lost" else "", b.anchor_text] for b in d.backlinks.delta_rows
            ]),
            ("Technical Health", [["Check", "This period", "Prev period", "Δ", "Status"]] + [
                [t.check, t.current if t.current is not None else "", t.previous if t.previous is not None else "", t.delta if t.delta is not None else "", ""] for t in d.technical_health_checks
            ]),
            ("AI Visibility", [["Prompt / question", "ChatGPT", "Perplexity", "Google AIO", "Gemini", "Cited URL"]] + [
                [a.prompt, a.chatgpt, a.perplexity, a.google_aio, a.gemini, a.cited_url] for a in d.ai_visibility
            ]),
            ("Wins Losses Risks", [["Type", "What happened", "Owner / next step"]] + [
                [r.item_type, r.what_happened, r.next_step] for r in d.wins_losses_risks
            ]),
            ("Next Month Plan", [["Initiative", "Effort", "Owner"]] + [
                [a.title, a.effort, a.owner] for a in d.priority_actions
            ]),
        ]
        for title, rows in tabs:
            sheet = wb.create_sheet(title=title)
            for row in rows:
                sheet.append(row)

        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
