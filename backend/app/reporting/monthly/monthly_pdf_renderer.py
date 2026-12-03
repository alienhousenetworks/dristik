"""13-Page White-Label Monthly SEO Report HTML & PDF Renderer."""
from __future__ import annotations

import html
from typing import Optional

from app.reporting.monthly.monthly_models import MonthlySeoReportData, PeriodMetric
from app.reporting.monthly.svg_charts import (
    render_audit_trend_svg,
    render_bar_chart_svg,
    render_donut_gauge_svg,
    render_line_chart_svg,
    render_visits_events_chart_svg,
)


def _esc(val: object) -> str:
    return html.escape(str(val if val is not None else ""))


def _fmt_int(val: Optional[float], fallback: str = "—") -> str:
    if val is None:
        return fallback
    return f"{int(round(val)):,}"


def _fmt_pct_delta(pct: Optional[float], label: str, invert: bool = False) -> str:
    if pct is None:
        return f'<div class="delta muted">– {label}</div>'
    is_good = (pct <= 0) if invert else (pct >= 0)
    arrow = "▲" if pct >= 0 else "▼"
    cls = "good" if is_good else "bad"
    return f'<div class="delta {cls}">{arrow} {abs(pct):.1f}% {label}</div>'


def _fmt_pos_delta(curr: Optional[float], prev: Optional[float], label: str) -> str:
    if curr is None or prev is None:
        return f'<div class="delta muted">– {label}</div>'
    diff = prev - curr  # positive = improved (lower position number)
    arrow = "▲" if diff >= 0 else "▼"
    cls = "good" if diff >= 0 else "bad"
    return f'<div class="delta {cls}">{arrow} {abs(diff):.1f} {label}</div>'


class MonthlyPdfRenderer:
    """Renders MonthlySeoReportData into a 13-page print-ready A4 HTML document & PDF."""

    @classmethod
    def render_html(cls, d: MonthlySeoReportData) -> str:
        accent = _esc(d.brand.accent_color or "#3b49df")
        agency = _esc(d.brand.prepared_by or "Dristik SEO")
        domain = _esc(d.domain)
        period = _esc(d.period_label)
        prev_short = _esc(d.prev_month_name[:3])
        ly = _esc(d.last_year_label)

        def page_wrap(num: int, body: str) -> str:
            return f"""
            <section class="page">
              <header class="page-hdr">
                <div class="hdr-left">{agency}</div>
                <div class="hdr-right"><strong>Monthly Report</strong><br/><span>{domain} · {period}</span></div>
              </header>
              <div class="page-body">{body}</div>
              <footer class="page-ftr">
                <div>Monthly Report · <strong>{domain}</strong></div>
                <div>{num} / 13</div>
              </footer>
            </section>"""

        # PAGE 1: Cover
        p1 = f"""
        <section class="page cover-page">
          <div class="cover-top">{agency}</div>
          <div class="cover-main">
            <div class="eyebrow">MONTHLY SEO REPORT</div>
            <h1 class="cover-title">How did the website<br/>do in {_esc(d.month_name)}?</h1>
            <div class="cover-domain">{domain}</div>
            <div class="cover-period">{period} · compared with {_esc(d.comparison_label)}</div>
            <div class="cover-kpis">
              <div class="cover-kpi">
                <div class="kpi-lbl">CLICKS FROM GOOGLE</div>
                <div class="kpi-val">{_fmt_int(d.organic_clicks.current)}</div>
                {_fmt_pct_delta(d.organic_clicks.mom_pct, f"vs {prev_short}")}
              </div>
              <div class="cover-kpi">
                <div class="kpi-lbl">WEBSITE VISITS</div>
                <div class="kpi-val">{_fmt_int(d.website_visits.current)}</div>
                {_fmt_pct_delta(d.website_visits.mom_pct, f"vs {prev_short}")}
              </div>
              <div class="cover-kpi">
                <div class="kpi-lbl">LEADS</div>
                <div class="kpi-val">{_fmt_int(d.leads.current, "Not tracked")}</div>
                {_fmt_pct_delta(d.leads.mom_pct, f"vs {prev_short}") if d.leads.mom_pct is not None else f'<div class="delta muted">prev: {_fmt_int(d.leads.previous, "none")}</div>'}
              </div>
            </div>
            <p class="cover-blurb">
              Google showed the site <strong>{_fmt_int(d.impressions.current)}</strong> times.
              <strong>{d.rank_tracking.total_tracked}</strong> tracked keywords,
              <strong>{_fmt_int(d.gbp.views_total, "0")}</strong> Business Profile views and a site health score of
              <strong>{_fmt_int(d.site_health.current)}</strong> complete the picture.
            </p>
          </div>
          <div class="cover-footer">
            <div><div class="cf-lbl">PREPARED FOR</div><strong>{_esc(d.brand.prepared_for or d.domain)}</strong><br/><span>{_esc(d.brand.client_domain or d.domain)}</span></div>
            <div><div class="cf-lbl">PREPARED BY</div><strong>{agency}</strong><br/><span>{_esc(d.brand.agency_domain)}</span></div>
            <div><div class="cf-lbl">DATA SOURCES</div><strong>{_esc(d.data_sources_summary)}</strong><br/><span>{_esc(d.data_sources_secondary)}</span></div>
          </div>
        </section>"""

        # PAGE 2: Executive Summary
        wins_li = "".join(f'<li><span class="dot-good">✓</span> {_esc(w)}</li>' for w in d.wins) or '<li class="muted">No major wins flagged yet.</li>'
        issues_li = "".join(f'<li><span class="dot-bad">!</span> {_esc(i)}</li>' for i in d.issues) or '<li class="muted">No critical issues flagged.</li>'
        steps_li = "".join(f'<li><span class="dot-num">{idx}</span> {_esc(s)}</li>' for idx, s in enumerate(d.next_steps, 1)) or '<li class="muted">Continue monitoring rankings.</li>'
        p2 = page_wrap(2, f"""
          <div class="eyebrow">EXECUTIVE SUMMARY</div>
          <h2>{_esc(d.headline)}</h2>
          <p class="sub">The six numbers that matter, compared with {_esc(d.prev_month_name)} and with {ly}.</p>
          <div class="grid-3">
            <div class="card"><div class="kpi-lbl">ORGANIC CLICKS</div><div class="kpi-val">{_fmt_int(d.organic_clicks.current)}</div>{_fmt_pct_delta(d.organic_clicks.mom_pct, f"vs {prev_short}")}{_fmt_pct_delta(d.organic_clicks.yoy_pct, f"vs {ly}")}</div>
            <div class="card"><div class="kpi-lbl">IMPRESSIONS</div><div class="kpi-val">{_fmt_int(d.impressions.current)}</div>{_fmt_pct_delta(d.impressions.mom_pct, f"vs {prev_short}")}{_fmt_pct_delta(d.impressions.yoy_pct, f"vs {ly}")}</div>
            <div class="card"><div class="kpi-lbl">AVERAGE POSITION</div><div class="kpi-val">{f"{d.avg_position.current:.1f}" if d.avg_position.current is not None else "—"}</div>{_fmt_pos_delta(d.avg_position.current, d.avg_position.previous, f"from {d.avg_position.previous:.1f}" if d.avg_position.previous else "")}{_fmt_pos_delta(d.avg_position.current, d.avg_position.last_year, f"vs {ly}")}</div>
            <div class="card"><div class="kpi-lbl">LEADS</div><div class="kpi-val">{_fmt_int(d.leads.current, "Not tracked")}</div><div class="delta muted">prev: {_fmt_int(d.leads.previous, "0")}</div></div>
            <div class="card"><div class="kpi-lbl">WEBSITE VISITS</div><div class="kpi-val">{_fmt_int(d.website_visits.current)}</div>{_fmt_pct_delta(d.website_visits.mom_pct, f"vs {prev_short}")}{_fmt_pct_delta(d.website_visits.yoy_pct, f"vs {ly}")}</div>
            <div class="card"><div class="kpi-lbl">SITE HEALTH</div><div class="kpi-val">{_fmt_int(d.site_health.current)}<span class="kpi-unit">/100</span></div><div class="delta muted">latest audit {_esc(d.latest_audit_date)}</div></div>
          </div>
          <div class="summary-box">
            <div class="eyebrow">SUMMARY · WRITTEN FROM THIS REPORT'S NUMBERS</div>
            <p>{_esc(d.executive_summary)}</p>
          </div>
          <div class="grid-3">
            <div class="card"><h3>Wins</h3><ul class="icon-list">{wins_li}</ul></div>
            <div class="card"><h3>Issues</h3><ul class="icon-list">{issues_li}</ul></div>
            <div class="card"><h3>Next steps</h3><ul class="icon-list">{steps_li}</ul></div>
          </div>
        """)

        # PAGE 3: Search Visibility at a Glance
        top10_rows = "".join(
            f"<tr><td>{_esc(k.query)}</td><td class='muted'>{_esc(k.page)}</td><td class='num'>{k.impressions:,}</td><td class='num'>{k.clicks:,}</td><td class='num'>{k.ctr*100:.2f}%</td><td class='num'>{k.position:.1f}</td></tr>"
            for k in d.top_keywords[:10]
        ) or "<tr><td colspan='6' class='muted'>No Search Console query data available.</td></tr>"
        p3 = page_wrap(3, f"""
          <div class="eyebrow">SEARCH VISIBILITY AT A GLANCE</div>
          <h2>Google sent {_fmt_int(d.organic_clicks.current)} clicks{_esc(f', {abs(round(d.organic_clicks.mom_pct))}% more than {d.prev_month_name}' if (d.organic_clicks.mom_pct or 0) > 0 else '')}</h2>
          <p class="sub">Clicks per day this month against last month, and the 10 searches that showed the site most often.</p>
          <div class="grid-3">
            <div class="card"><div class="kpi-lbl">ORGANIC CLICKS</div><div class="kpi-val">{_fmt_int(d.organic_clicks.current)}</div>{_fmt_pct_delta(d.organic_clicks.mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">ORGANIC VISITS (ANALYTICS)</div><div class="kpi-val">{_fmt_int(d.organic_visits)}</div><div class="delta muted">from Google Analytics</div></div>
            <div class="card"><div class="kpi-lbl">LEADS FROM ORGANIC</div><div class="kpi-val small">{_fmt_int(d.ga4_key_events_count) if d.ga4_key_events_tracked else "Not tracked"}</div><div class="delta muted">{"Tracked via GA4 key events" if d.ga4_key_events_tracked else "Analytics records no enquiry event"}</div></div>
          </div>
          <h3>Clicks per day</h3>
          {render_line_chart_svg(d.daily_clicks_current, d.daily_clicks_previous, primary_color=accent)}
          <h3>Top 10 searches by impressions</h3>
          <table><thead><tr><th>SEARCH</th><th>PAGE</th><th class="num">IMPRESSIONS</th><th class="num">CLICKS</th><th class="num">CTR</th><th class="num">POSITION</th></tr></thead><tbody>{top10_rows}</tbody></table>
        """)

        # PAGE 4: Leads and Actions
        lead_rows = "".join(
            f"<div class='kv-row'><span>{_esc(ls.source)}</span><strong>{ls.count if ls.status == 'measured' and ls.count is not None else _esc(ls.status.replace('_', ' '))}</strong></div>"
            for ls in d.leads_by_source
        )
        lp_rows = "".join(f"<div class='kv-row'><span>{_esc(lp.page)}</span><strong>{lp.visits:,} visits</strong></div>" for lp in d.top_landing_pages[:3]) or "<div class='muted'>No landing page data.</div>"
        action_cards = "".join(
            f"""<div class="action-card"><div class="action-num">{idx}</div><div class="action-txt"><strong>{_esc(a.title)}</strong><div>{_esc(a.description)}</div></div><span class="pill">{_esc(a.category)}</span></div>"""
            for idx, a in enumerate(d.priority_actions[:5], 1)
        ) or "<div class='card muted'>No priority actions generated yet.</div>"
        p4 = page_wrap(4, f"""
          <div class="eyebrow">LEADS AND ACTIONS</div>
          <h2>{_fmt_int(d.leads.current, "0")} leads this month</h2>
          <p class="sub">Leads recorded by website tools, Analytics key events, and Business Profile calls.</p>
          <div class="grid-2">
            <div class="card"><h3>Leads by source</h3>{lead_rows}</div>
            <div class="card"><h3>Top converting / visited pages</h3>{lp_rows}</div>
          </div>
          <h3>Five priority actions for next month</h3>
          {action_cards}
        """)

        # PAGE 5: Search Console Performance
        b_c = d.brand_clicks or 0
        nb_c = d.non_brand_clicks or 0
        tot_b = max(1, b_c + nb_c)
        dev_str = " · ".join(f"{_esc(k)} <strong>{v:.0f}%</strong>" for k, v in d.device_impressions.items()) or "No device split data available."
        p5 = page_wrap(5, f"""
          <div class="eyebrow">SEARCH CONSOLE PERFORMANCE</div>
          <h2>Search Console summary</h2>
          <p class="sub">{_esc(d.month_name)} against {_esc(d.prev_month_name)} and against {ly}. Lower position is better.</p>
          <table>
            <thead><tr><th>METRIC</th><th class="num">{ly}</th><th class="num">{prev_short}</th><th class="num">{_esc(d.month_name[:3])}</th><th class="num">VS {prev_short}</th><th class="num">VS LAST YEAR</th></tr></thead>
            <tbody>
              <tr><td>Clicks</td><td class="num">{_fmt_int(d.organic_clicks.last_year)}</td><td class="num">{_fmt_int(d.organic_clicks.previous)}</td><td class="num"><strong>{_fmt_int(d.organic_clicks.current)}</strong></td><td class="num">{f"{d.organic_clicks.mom_pct:+.1f}%" if d.organic_clicks.mom_pct is not None else "—"}</td><td class="num">{f"{d.organic_clicks.yoy_pct:+.1f}%" if d.organic_clicks.yoy_pct is not None else "—"}</td></tr>
              <tr><td>Impressions</td><td class="num">{_fmt_int(d.impressions.last_year)}</td><td class="num">{_fmt_int(d.impressions.previous)}</td><td class="num"><strong>{_fmt_int(d.impressions.current)}</strong></td><td class="num">{f"{d.impressions.mom_pct:+.1f}%" if d.impressions.mom_pct is not None else "—"}</td><td class="num">{f"{d.impressions.yoy_pct:+.1f}%" if d.impressions.yoy_pct is not None else "—"}</td></tr>
              <tr><td>Click rate (CTR)</td><td class="num">{f"{d.ctr.last_year*100:.2f}%" if d.ctr.last_year is not None else "—"}</td><td class="num">{f"{d.ctr.previous*100:.2f}%" if d.ctr.previous is not None else "—"}</td><td class="num"><strong>{f"{d.ctr.current*100:.2f}%" if d.ctr.current is not None else "—"}</strong></td><td class="num">—</td><td class="num">—</td></tr>
              <tr><td>Average position</td><td class="num">{f"{d.avg_position.last_year:.1f}" if d.avg_position.last_year is not None else "—"}</td><td class="num">{f"{d.avg_position.previous:.1f}" if d.avg_position.previous is not None else "—"}</td><td class="num"><strong>{f"{d.avg_position.current:.1f}" if d.avg_position.current is not None else "—"}</strong></td><td class="num">{f"{(d.avg_position.previous - d.avg_position.current):+.1f}" if d.avg_position.current is not None and d.avg_position.previous is not None else "—"}</td><td class="num">{f"{(d.avg_position.last_year - d.avg_position.current):+.1f}" if d.avg_position.current is not None and d.avg_position.last_year is not None else "—"}</td></tr>
            </tbody>
          </table>
          <h3>Impressions per day</h3>
          {render_line_chart_svg(d.daily_impressions_current, d.daily_impressions_previous, d.daily_impressions_last_year, primary_color=accent)}
          <div class="grid-2" style="margin-top:14px;">
            <div class="card"><h3>Brand and non-brand clicks</h3><div class="bar-track"><div class="bar-fill" style="width:{(nb_c/tot_b)*100:.1f}%;background:{accent};"></div></div><div class="small muted">Without brand: <strong>{nb_c:,}</strong> · With brand: <strong>{b_c:,}</strong></div></div>
            <div class="card"><h3>Impressions by device</h3><div class="small">{dev_str}</div></div>
          </div>
        """)

        # PAGE 6: Top 25 Keywords
        top25_rows = "".join(
            f"<tr><td>{_esc(k.query)}</td><td class='num'>{k.impressions:,}</td><td class='num'>{f'{k.impressions_mom_pct:+.1f}%' if k.impressions_mom_pct is not None else '–'}</td><td class='num'>{k.clicks:,}</td><td class='num'>{k.ctr*100:.2f}%</td><td class='num'>{k.position:.1f}</td><td class='num'>{f'{k.position_change:+.1f}' if k.position_change is not None else '–'}</td></tr>"
            for k in d.top_keywords[:25]
        ) or "<tr><td colspan='7' class='muted'>No keyword data available.</td></tr>"
        p6 = page_wrap(6, f"""
          <div class="eyebrow">TOP KEYWORDS BY IMPRESSIONS</div>
          <h2>Top 25 searches by impressions</h2>
          <p class="sub">Searches with the most impressions this month and change since {_esc(d.prev_month_name)}.</p>
          <table class="compact"><thead><tr><th>SEARCH</th><th class="num">IMPR.</th><th class="num">CHANGE</th><th class="num">CLICKS</th><th class="num">CTR</th><th class="num">POSITION</th><th class="num">POS. CHANGE</th></tr></thead><tbody>{top25_rows}</tbody></table>
        """)

        # PAGE 7: Keyword Opportunities
        qw_rows = "".join(
            f"<tr><td><strong>{_esc(q.query)}</strong><br/><span class='muted small'>{_esc(q.page)}</span></td><td class='num'>{q.position:.1f}</td><td class='num'>{q.impressions:,}</td><td class='num'>{q.clicks:,}</td><td class='num'>{q.ctr*100:.2f}%</td><td class='num good'>+{q.extra_clicks:,}</td></tr>"
            for q in d.quick_wins
        ) or "<tr><td colspan='6' class='muted'>No page-two quick wins detected.</td></tr>"
        ctr_rows = "".join(
            f"<tr><td><strong>{_esc(c.query)}</strong><br/><span class='muted small'>{_esc(c.page)} · {_esc(c.suggestion)}</span></td><td class='num'>{c.position:.1f}</td><td class='num'>{c.impressions:,}</td><td class='num'>{c.ctr*100:.2f}%</td><td class='num'>{c.expected_ctr*100:.0f}%</td></tr>"
            for c in d.ctr_opportunities
        ) or "<tr><td colspan='5' class='muted'>No low-CTR top-5 opportunities detected.</td></tr>"
        tot_extra = sum(q.extra_clicks for q in d.quick_wins)
        p7 = page_wrap(7, f"""
          <div class="eyebrow">KEYWORD OPPORTUNITIES</div>
          <h2>{len(d.quick_wins)} searches sit just off page one</h2>
          <p class="sub">Quick wins already rank in positions 8–20 and get real demand.</p>
          <h3>Quick wins</h3>
          <table><thead><tr><th>SEARCH · PAGE</th><th class="num">POSITION</th><th class="num">IMPRESSIONS</th><th class="num">CLICKS</th><th class="num">CTR</th><th class="num">EXTRA CLICKS</th></tr></thead><tbody>{qw_rows}</tbody></table>
          <p class="small muted">Extra clicks = impressions × (8% − current CTR): estimated monthly gain on page one.</p>
          <h3>Good position, few clicks</h3>
          <table><thead><tr><th>SEARCH · PAGE</th><th class="num">POSITION</th><th class="num">IMPRESSIONS</th><th class="num">CTR</th><th class="num">EXPECTED</th></tr></thead><tbody>{ctr_rows}</tbody></table>
          <div class="callout"><strong>WHAT THIS MEANS</strong><br/>Together these quick wins could add about <strong>{tot_extra:,}</strong> clicks a month.</div>
        """)

        # PAGE 8: Pages from Search
        pg_rows = "".join(
            f"<tr><td>{_esc(p.page)}</td><td class='muted'>{_esc(p.top_search)}</td><td class='num'>{p.clicks:,}</td><td class='num'>{'new' if p.is_new else (f'{p.clicks_delta:+d}' if p.clicks_delta is not None else '–')}</td><td class='num'>{p.position:.1f}</td></tr>"
            for p in d.pages_from_search[:10]
        ) or "<tr><td colspan='5' class='muted'>No page performance data available.</td></tr>"
        gainers_li = "".join(f"<div class='kv-row'><span class='good'>▲ {_esc(g.page)}</span><strong>{g.prev_clicks or 0} → {g.clicks}</strong></div>" for g in d.biggest_gainers) or "<div class='muted'>None</div>"
        losers_li = "".join(f"<div class='kv-row'><span class='bad'>▼ {_esc(l.page)}</span><strong>{l.prev_clicks or 0} → {l.clicks}</strong></div>" for l in d.biggest_losers) or "<div class='muted'>None</div>"
        p8 = page_wrap(8, f"""
          <div class="eyebrow">PAGES FROM SEARCH</div>
          <h2>Top landing pages from Google Search</h2>
          <p class="sub">Pages with the most clicks from Google and biggest gains and losses since {_esc(d.prev_month_name)}.</p>
          <table><thead><tr><th>PAGE</th><th>TOP SEARCH</th><th class="num">CLICKS</th><th class="num">VS {prev_short}</th><th class="num">POSITION</th></tr></thead><tbody>{pg_rows}</tbody></table>
          <div class="grid-2" style="margin-top:16px;">
            <div class="card"><h3>Biggest gainers</h3>{gainers_li}</div>
            <div class="card"><h3>Biggest losers</h3>{losers_li}</div>
          </div>
        """)

        # PAGE 9: Traffic & Acquisition (GA4)
        ch_rows = "".join(
            f"<div class='ch-row'><span>{_esc(c.channel)}</span><div class='ch-bar'><div style='width:{min(100, c.share_pct):.1f}%;background:{accent};'></div></div><strong>{c.visits:,} · {c.share_pct:.1f}%</strong></div>"
            for c in d.channels
        ) or "<div class='muted'>No channel acquisition data available.</div>"
        ga_lp_rows = "".join(f"<tr><td>{_esc(lp.page)}</td><td class='num'>{lp.visits:,}</td><td class='num'>{lp.share_pct:.1f}%</td></tr>" for lp in d.top_landing_pages) or "<tr><td colspan='3' class='muted'>No landing page data.</td></tr>"
        p9 = page_wrap(9, f"""
          <div class="eyebrow">TRAFFIC AND ACQUISITION · GOOGLE ANALYTICS</div>
          <h2>{_fmt_int(d.website_visits.current)} visits in {_esc(d.month_name)}</h2>
          <p class="sub">All website visits, where people came from, and the pages they landed on.</p>
          <div class="grid-4">
            <div class="card"><div class="kpi-lbl">VISITS</div><div class="kpi-val">{_fmt_int(d.website_visits.current)}</div>{_fmt_pct_delta(d.website_visits.mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">PEOPLE</div><div class="kpi-val">{_fmt_int(d.people.current)}</div>{_fmt_pct_delta(d.people.mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">NEW PEOPLE</div><div class="kpi-val">{_fmt_int(d.new_people)}</div><div class="delta muted">new visitors</div></div>
            <div class="card"><div class="kpi-lbl">ENGAGED VISITS</div><div class="kpi-val">{f"{d.engaged_visits_pct.current:.1f}%" if d.engaged_visits_pct.current is not None else "—"}</div></div>
          </div>
          <h3>Visits by channel</h3>
          <div class="card">{ch_rows}</div>
          <h3>Top landing pages</h3>
          <table><thead><tr><th>LANDING PAGE</th><th class="num">VISITS</th><th class="num">SHARE</th></tr></thead><tbody>{ga_lp_rows}</tbody></table>
        """)

        # PAGE 10: Leads & Conversions (GA4)
        p10 = page_wrap(10, f"""
          <div class="eyebrow">LEADS AND CONVERSIONS · GOOGLE ANALYTICS</div>
          <h2>{"Analytics tracked " + str(d.ga4_key_events_count) + " key events" if d.ga4_key_events_tracked else "Analytics measures no enquiries yet"}</h2>
          <p class="sub">{"Conversions recorded via GA4 key events." if d.ga4_key_events_tracked else "Analytics counted 0 key events this month. That means enquiries are not tracked, not that nobody asked."}</p>
          <div class="grid-3">
            <div class="card"><div class="kpi-lbl">KEY EVENTS (ENQUIRIES)</div><div class="kpi-val small">{_fmt_int(d.ga4_key_events_count) if d.ga4_key_events_tracked else "Not tracked"}</div><div class="delta muted">recorded in {_esc(d.month_name)}</div></div>
            <div class="card"><div class="kpi-lbl">CONVERSION RATE</div><div class="kpi-val small">{f"{(d.ga4_key_events_count / d.website_visits.current * 100):.2f}%" if (d.ga4_key_events_tracked and d.website_visits.current) else "–"}</div><div class="delta muted">{"of website visits" if d.ga4_key_events_tracked else "needs key events first"}</div></div>
            <div class="card"><div class="kpi-lbl">LAST KEY EVENT</div><div class="kpi-val small">{_esc(d.ga4_last_key_event_label or "None")}</div></div>
          </div>
          <h3>Visits per month and key events</h3>
          {render_visits_events_chart_svg(d.monthly_visits_events)}
          <div class="card" style="margin-top:16px;">
            <h3>Set up enquiry tracking</h3>
            <ol class="small">
              <li>In Google Analytics, open <strong>Admin → Events</strong> and verify contact form, phone clicks, and chat events fire.</li>
              <li>Mark those events as key events (<strong>Admin → Key events</strong>).</li>
              <li>Send one test enquiry and confirm it appears in Realtime within a few minutes.</li>
            </ol>
          </div>
        """)

        # PAGE 11: Google Business Profile
        gbp = d.gbp
        gbp_bars = [(pt.date[-2:], pt.value, accent) for pt in gbp.daily_views]
        p11 = page_wrap(11, f"""
          <div class="eyebrow">GOOGLE BUSINESS PROFILE</div>
          <h2>{_fmt_int(gbp.views_total, "Not connected")} profile views</h2>
          <p class="sub">How often the profile was seen on Google Search and Maps, and what people did from it.</p>
          <div class="grid-4">
            <div class="card"><div class="kpi-lbl">VIEWS ON MAPS</div><div class="kpi-val">{_fmt_int(gbp.views_maps)}</div>{_fmt_pct_delta(gbp.views_maps_mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">VIEWS ON SEARCH</div><div class="kpi-val">{_fmt_int(gbp.views_search)}</div>{_fmt_pct_delta(gbp.views_search_mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">DIRECTION REQUESTS</div><div class="kpi-val">{_fmt_int(gbp.direction_requests)}</div>{_fmt_pct_delta(gbp.direction_requests_mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">WEBSITE CLICKS</div><div class="kpi-val">{_fmt_int(gbp.website_clicks)}</div>{_fmt_pct_delta(gbp.website_clicks_mom_pct, f"vs {prev_short}")}</div>
            <div class="card"><div class="kpi-lbl">CALLS</div><div class="kpi-val">{_fmt_int(gbp.calls)}</div></div>
            <div class="card"><div class="kpi-lbl">MESSAGES</div><div class="kpi-val">{_fmt_int(gbp.messages)}</div></div>
            <div class="card"><div class="kpi-lbl">BOOKINGS</div><div class="kpi-val">{_fmt_int(gbp.bookings)}</div></div>
            <div class="card"><div class="kpi-lbl">RATING</div><div class="kpi-val small">{f"{gbp.rating:.1f} ★" if gbp.rating is not None else "Not available"}</div></div>
          </div>
          <h3>Profile views per day</h3>
          {render_bar_chart_svg(gbp_bars, show_values_top=False)}
          <div class="grid-2" style="margin-top:14px;">
            <div class="card"><h3>Search terms</h3><p class="small muted">{_esc(gbp.search_terms_note)}</p></div>
            <div class="card"><h3>Reviews</h3><p class="small muted">{_esc(gbp.reviews_note)}</p></div>
          </div>
        """)

        # PAGE 12: Rank Tracking
        rt = d.rank_tracking
        rt_bars = [
            ("Top 3", float(rt.top_3), "#16a34a"),
            ("4–10", float(rt.pos_4_10), "#22c55e"),
            ("11–20", float(rt.pos_11_20), accent),
            ("21–30", float(rt.pos_21_30), accent),
            ("31–50", float(rt.pos_31_50), accent),
            ("Not in top 50", float(rt.not_in_top_50), "#e2e8f0"),
        ]
        rt_rows = "".join(
            f"<tr><td>{_esc(k.keyword)}</td><td class='num'>{int(round(k.position)) if k.position is not None else '–'}</td><td class='num'>{f'{k.delta:+.1f}' if k.delta is not None else '–'}</td><td class='muted'>{_esc(k.ranking_page)}</td></tr>"
            for k in rt.keywords[:10]
        ) or "<tr><td colspan='4' class='muted'>No tracked keywords configured yet.</td></tr>"
        p12 = page_wrap(12, f"""
          <div class="eyebrow">RANK TRACKING</div>
          <h2>{rt.top_3 + rt.pos_4_10} of {rt.total_tracked} tracked keywords are on page one</h2>
          <p class="sub">{rt.total_tracked - rt.not_in_top_50} keywords rank in Google's top 50; {rt.not_in_top_50} are outside the top 50. Location: {_esc(rt.location)}.</p>
          {render_bar_chart_svg(rt_bars, show_values_top=True)}
          <div class="grid-3" style="margin-top:12px;">
            <div class="card"><div class="kpi-lbl">BEST POSITION</div><div class="kpi-val">{f"#{rt.best_position}" if rt.best_position else "—"}</div><div class="delta muted">{_esc(rt.best_keyword)}</div></div>
            <div class="card"><div class="kpi-lbl">PAGE TWO (11–20)</div><div class="kpi-val">{rt.pos_11_20}</div><div class="delta muted">closest to page one</div></div>
            <div class="card"><div class="kpi-lbl">MOVED UP / DOWN</div><div class="kpi-val small">{f"{rt.moved_up} / {rt.moved_down}" if rt.has_prior_period else "–"}</div><div class="delta muted">{"vs previous period" if rt.has_prior_period else "no check in previous period"}</div></div>
          </div>
          <h3>Best positions</h3>
          <table><thead><tr><th>KEYWORD</th><th class="num">POSITION</th><th class="num">CHANGE</th><th>RANKING PAGE</th></tr></thead><tbody>{rt_rows}</tbody></table>
        """)

        # PAGE 13: Site Health & Next Month's Plan
        issue_rows = "".join(
            f"<tr><td><span class='pill-err'>{_esc(i.level)}</span></td><td><strong>{_esc(i.issue)}</strong></td><td class='muted'>{_esc(i.how_to_fix)}</td></tr>"
            for i in d.top_site_issues[:5]
        ) or "<tr><td colspan='3' class='muted'>No critical site health problems found.</td></tr>"
        bl = d.backlinks
        p13 = page_wrap(13, f"""
          <div class="eyebrow">SITE HEALTH AND NEXT MONTH'S PLAN</div>
          <h2>Site health {_fmt_int(d.site_health.current)} out of 100</h2>
          <p class="sub">From the latest site audit on {_esc(d.latest_audit_date)}, with <strong>{d.site_health_problems_count}</strong> problems and <strong>{d.site_health_warnings_count}</strong> warnings.</p>
          <div class="health-row">
            <div>{render_donut_gauge_svg(d.site_health.current)}</div>
            <div style="flex:1;">{render_audit_trend_svg(d.audit_score_history)}</div>
          </div>
          <h3>Top issues to fix</h3>
          <table><thead><tr><th>LEVEL</th><th>ISSUE</th><th>HOW TO FIX</th></tr></thead><tbody>{issue_rows}</tbody></table>
          <div class="grid-3" style="margin-top:14px;">
            <div class="card"><div class="kpi-lbl">WEBSITES LINKING HERE</div><div class="kpi-val">{_fmt_int(bl.referring_domains)}</div><div class="delta muted">referring domains</div></div>
            <div class="card"><div class="kpi-lbl">BACKLINKS</div><div class="kpi-val">{_fmt_int(bl.backlinks_total)}</div><div class="delta muted">{f"{bl.follow_pct:.0f}% follow links" if bl.follow_pct is not None else "total backlinks"}</div></div>
            <div class="card"><div class="kpi-lbl">AUTHORITY SCORE</div><div class="kpi-val">{_fmt_int(bl.authority_score)}<span class="kpi-unit">/{bl.authority_scale:,}</span></div><div class="delta muted">{_esc(bl.authority_source)}</div></div>
          </div>
          <div class="callout" style="margin-top:14px;"><strong>NEXT MONTH</strong><br/>{_esc(" · ".join(d.next_steps) or "Focus on the top 5 priority actions listed on page 4.")}</div>
        """)

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Monthly SEO Report · {domain}</title>
<style>
  @page {{ size: A4; margin: 0; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif; color: #0f172a; background: #fff; font-size: 11px; line-height: 1.45; }}
  .page {{ width: 210mm; min-height: 297mm; padding: 14mm 16mm; page-break-after: always; display: flex; flex-direction: column; position: relative; }}
  .page:last-child {{ page-break-after: auto; }}
  .cover-page {{ background: linear-gradient(160deg, #ffffff 60%, #f5f3ff 100%); justify-content: space-between; }}
  .cover-top {{ font-size: 12px; color: #475569; font-weight: 600; }}
  .cover-title {{ font-size: 36px; line-height: 1.1; margin: 8px 0 14px; color: #0f172a; }}
  .cover-domain {{ font-size: 16px; font-weight: 700; color: #1e293b; }}
  .cover-period {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
  .cover-kpis {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; margin: 28px 0 18px; max-width: 460px; }}
  .cover-blurb {{ max-width: 480px; font-size: 12px; color: #334155; }}
  .cover-footer {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; border-top: 1px solid #e2e8f0; padding-top: 14px; font-size: 10px; color: #475569; }}
  .cf-lbl {{ font-size: 8.5px; letter-spacing: .08em; color: #64748b; font-weight: 700; margin-bottom: 4px; }}
  .page-hdr {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 1px solid #e2e8f0; padding-bottom: 8px; margin-bottom: 14px; font-size: 10px; color: #64748b; }}
  .hdr-right {{ text-align: right; }}
  .page-body {{ flex: 1; }}
  .page-ftr {{ display: flex; justify-content: space-between; border-top: 1px solid #e2e8f0; padding-top: 8px; margin-top: 12px; font-size: 9.5px; color: #64748b; }}
  .eyebrow {{ font-size: 9px; font-weight: 700; letter-spacing: .12em; color: {accent}; text-transform: uppercase; margin-bottom: 4px; }}
  h2 {{ font-size: 20px; margin: 0 0 6px; color: #0f172a; }}
  h3 {{ font-size: 12px; margin: 12px 0 6px; color: #0f172a; }}
  .sub {{ color: #475569; margin: 0 0 14px; font-size: 11px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }}
  .grid-3 {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 12px; }}
  .card {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 11px 12px; background: #fff; }}
  .kpi-lbl {{ font-size: 8.5px; font-weight: 700; letter-spacing: .06em; color: #64748b; margin-bottom: 4px; }}
  .kpi-val {{ font-size: 22px; font-weight: 800; color: #0f172a; line-height: 1.15; }}
  .kpi-val.small {{ font-size: 15px; }}
  .kpi-unit {{ font-size: 11px; font-weight: 500; color: #64748b; }}
  .delta {{ font-size: 9.5px; margin-top: 3px; }}
  .good {{ color: #16a34a; }} .bad {{ color: #dc2626; }} .muted {{ color: #64748b; }}
  .small {{ font-size: 9.5px; }}
  .summary-box {{ border: 1px solid #c7d2fe; background: #f8faff; border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; }}
  .summary-box p {{ margin: 4px 0 0; font-size: 11px; color: #1e293b; }}
  .icon-list {{ list-style: none; padding: 0; margin: 6px 0 0; }}
  .icon-list li {{ margin-bottom: 7px; font-size: 10px; display: flex; gap: 6px; }}
  .dot-good {{ color: #16a34a; font-weight: 700; }} .dot-bad {{ color: #dc2626; font-weight: 700; }} .dot-num {{ color: {accent}; font-weight: 700; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 10px; margin-top: 4px; }}
  table.compact td, table.compact th {{ padding: 3.5px 6px; font-size: 9.2px; }}
  th {{ text-align: left; font-size: 8.5px; color: #64748b; border-bottom: 1px solid #cbd5e1; padding: 5px 6px; letter-spacing: .04em; }}
  td {{ border-bottom: 1px solid #f1f5f9; padding: 5.5px 6px; vertical-align: top; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .kv-row {{ display: flex; justify-content: space-between; padding: 5px 0; border-bottom: 1px solid #f1f5f9; font-size: 10.5px; }}
  .action-card {{ display: flex; align-items: flex-start; gap: 10px; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 12px; margin-bottom: 8px; }}
  .action-num {{ width: 22px; height: 22px; border-radius: 6px; background: #1e293b; color: #fff; font-weight: 700; display: flex; align-items: center; justify-content: center; flex-shrink: 0; font-size: 10px; }}
  .action-txt {{ flex: 1; font-size: 10px; color: #334155; }}
  .action-txt strong {{ display: block; color: #0f172a; margin-bottom: 2px; font-size: 11px; }}
  .pill {{ background: #eef2ff; color: {accent}; padding: 2px 8px; border-radius: 99px; font-size: 9px; font-weight: 600; white-space: nowrap; }}
  .pill-err {{ background: #fee2e2; color: #dc2626; padding: 2px 7px; border-radius: 99px; font-size: 8.5px; font-weight: 700; }}
  .callout {{ border-left: 3px solid {accent}; background: #f8faff; border-radius: 6px; padding: 10px 12px; font-size: 10.5px; margin-top: 10px; }}
  .bar-track {{ height: 10px; background: #e2e8f0; border-radius: 99px; overflow: hidden; margin: 8px 0; }}
  .bar-fill {{ height: 100%; }}
  .ch-row {{ display: flex; align-items: center; gap: 10px; margin-bottom: 6px; font-size: 10px; }}
  .ch-row span {{ width: 110px; }}
  .ch-bar {{ flex: 1; height: 7px; background: #f1f5f9; border-radius: 99px; overflow: hidden; }}
  .ch-bar div {{ height: 100%; border-radius: 99px; }}
  .health-row {{ display: flex; align-items: center; gap: 18px; margin: 10px 0 14px; }}
  .empty-chart {{ border: 1px dashed #cbd5e1; border-radius: 8px; padding: 18px; text-align: center; color: #64748b; font-size: 10px; }}
</style>
</head>
<body>
{p1}{p2}{p3}{p4}{p5}{p6}{p7}{p8}{p9}{p10}{p11}{p12}{p13}
</body>
</html>"""

    @classmethod
    async def render_pdf_bytes(cls, data: MonthlySeoReportData) -> bytes:
        from app.seo.reporting.enterprise_pdf_engine import enterprise_pdf_engine

        html_doc = cls.render_html(data)
        return await enterprise_pdf_engine.render_pdf_bytes(html_doc)
