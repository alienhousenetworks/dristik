"""Print + screen stylesheet for Dristik audit books.

Editorial white-paper system: white canvas, hairline rules, serif headings,
sans body at 10pt, tabular numerals, no tinted cards. Each book carries one
pillar accent (Complete: slate + teal, SEO: indigo, GEO: teal, AEO: violet,
CRO: amber). Triage uses shape + word + restrained colour so it reads in
black-and-white print.
"""

ACCENTS = {
    "COMPLETE": ("#0f766e", "#334155"),
    "SEO": ("#4338ca", "#312e81"),
    "GEO": ("#0f766e", "#134e4a"),
    "AEO": ("#6d28d9", "#4c1d95"),
    "CRO": ("#b45309", "#78350f"),
}

FONT_IMPORT = (
    "@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600"
    "&family=Source+Sans+3:ital,wght@0,400;0,600;0,700;1,400"
    "&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600;8..60,700&display=swap');"
)


def stylesheet(book: str, *, for_pdf: bool) -> str:
    accent, accent_deep = ACCENTS.get(book, ACCENTS["COMPLETE"])
    fonts = "" if for_pdf else FONT_IMPORT
    return fonts + CSS.replace("__ACCENT__", accent).replace("__ACCENT_DEEP__", accent_deep)


CSS = r"""
:root {
  --paper: #ffffff;
  --canvas: #f2f1ef;
  --charcoal: #1f2328;
  --ink: #33383d;
  --muted: #646a70;
  --rule: #dcdcd8;
  --accent: __ACCENT__;
  --accent-deep: __ACCENT_DEEP__;
  --crimson: #b91c1c;
  --amber: #b45309;
  --forest: #15803d;
  --slate: #64748b;
  --code-bg: #f6f6f4;
  --serif: 'Source Serif 4', Charter, 'Iowan Old Style', Georgia, 'Times New Roman', serif;
  --sans: 'Source Sans 3', 'Helvetica Neue', Helvetica, Arial, sans-serif;
  --mono: 'IBM Plex Mono', Menlo, Consolas, 'Liberation Mono', monospace;
}
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  margin: 0; background: var(--paper); color: var(--ink);
  font-family: var(--sans); font-size: 10pt; line-height: 1.55;
  font-variant-numeric: tabular-nums; -webkit-font-smoothing: antialiased;
}

/* ---------------- Page geometry ---------------- */
@page { size: A4 portrait; margin: 19mm 19mm 20mm 19mm; }
@page cover { margin: 0; }
.cover { page: cover; }
.chapter { break-before: page; }
.chapter.first { break-before: auto; }
.keep { break-inside: avoid; }
h2, h3, h4 { break-after: avoid; }
tr, .figure, .dossier, .kpi, .f-head, .f-title, .ev li { break-inside: avoid; }
.f-title { break-after: avoid; }
.anchor { font-size: 1px; line-height: 1px; color: #ffffff; display: block; height: 1px; overflow: hidden; }

/* ---------------- Screen viewer ---------------- */
@media screen {
  body { background: var(--canvas); }
  .sheet { max-width: 210mm; margin: 24px auto; background: var(--paper);
           box-shadow: 0 2px 14px rgba(31,35,40,.08); padding: 18mm 19mm; }
  .cover { min-height: 297mm; margin: -18mm -19mm 0 -19mm; }
  .chapter { border-top: 6px solid var(--canvas); margin: 18mm -19mm 0; padding: 18mm 19mm 0; }
  .viewer { position: sticky; top: 0; z-index: 50; background: var(--charcoal); color: #fff;
            padding: 9px 24px; display: flex; justify-content: space-between; align-items: center;
            gap: 16px; border-bottom: 2px solid var(--accent); font-size: 12px; }
  .viewer b { font-family: var(--serif); font-size: 14px; }
  .viewer span { color: #c9cdd2; font-family: var(--mono); font-size: 11px; margin-left: 10px; }
  .viewer button { background: transparent; color: #fff; border: 1px solid #646a70; padding: 5px 11px;
                   font: 600 11.5px var(--sans); cursor: pointer; margin-left: 6px; }
  .viewer button.on { background: var(--accent); border-color: var(--accent); }
  .viewer button.print { background: #fff; color: var(--charcoal); border-color: #fff; }
  body.broken-only [data-triage="risk"], body.broken-only [data-triage="pass"],
  body.broken-only [data-triage="unchecked"] { display: none !important; }
}
@media print { .viewer { display: none !important; } .sheet { padding: 0; } }

/* ---------------- Cover ---------------- */
.cover { height: 297mm; padding: 24mm 22mm 20mm; display: flex; flex-direction: column;
         justify-content: space-between; position: relative; }
.cover::before { content: ""; position: absolute; top: 0; left: 0; right: 0; height: 6px; background: var(--accent); }
.mast { display: flex; justify-content: space-between; align-items: flex-start;
        border-bottom: 1.5px solid var(--charcoal); padding-bottom: 12px; }
.mast .date { font-size: 10pt; font-weight: 600; color: var(--charcoal); }
.mast .pub { text-align: right; }
.mast .pub b { font-family: var(--serif); font-size: 24pt; line-height: 1; color: var(--charcoal); letter-spacing: -.02em; }
.mast .pub span { display: block; font-family: var(--mono); font-size: 8pt; color: var(--accent); margin-top: 4px; }
.cover-body { margin: auto 0; padding: 14mm 0; }
.bars { display: flex; gap: 6px; margin-bottom: 16px; }
.bars i { display: block; height: 5px; }
.bars i:nth-child(1) { width: 56px; background: var(--accent); }
.bars i:nth-child(2) { width: 28px; background: var(--accent-deep); opacity: .55; }
.bars i:nth-child(3) { width: 12px; background: var(--charcoal); }
.kicker { font-size: 8.5pt; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: var(--accent); margin-bottom: 6px; }
.cover h1 { font-family: var(--serif); font-size: 31pt; font-weight: 700; line-height: 1.12;
            color: var(--charcoal); margin: 0 0 14px; letter-spacing: -.015em; }
.cover .domain { font-family: var(--mono); font-size: 12.5pt; font-weight: 500; color: var(--charcoal);
                 padding: 6px 0; border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule);
                 display: inline-block; margin-bottom: 14px; }
.cover .lede { font-family: var(--serif); font-size: 11.5pt; line-height: 1.55; color: var(--muted); max-width: 150mm; margin: 0; }
.cover-score { display: flex; gap: 0; margin-top: 12mm; border-top: 1.5px solid var(--charcoal); border-bottom: 1px solid var(--rule); }
.cover-score div { flex: 1; padding: 8px 10px 9px 0; }
.cover-score div + div { padding-left: 10px; border-left: 1px solid var(--rule); }
.cover-score small { display: block; font-family: var(--mono); font-size: 8pt; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
.cover-score strong { font-family: var(--serif); font-size: 20pt; color: var(--charcoal); line-height: 1.15; }
.cover-score em { font-style: normal; font-size: 9pt; color: var(--muted); margin-left: 4px; }
table.cover-foot { margin: 0; border-top: 1.5px solid var(--charcoal); }
table.cover-foot th { font-family: var(--mono); font-size: 8pt; font-weight: 500; text-transform: uppercase;
                      letter-spacing: .05em; color: var(--muted); border: 0; padding: 8px 6px 2px 0; }
table.cover-foot td { font-size: 9.5pt; font-weight: 700; color: var(--charcoal); border: 0; padding: 0 6px 0 0; }
table.cover-foot tbody tr:last-child td { border: 0; }

/* ---------------- Typography ---------------- */
h2 { font-family: var(--serif); font-size: 18pt; font-weight: 700; line-height: 1.18; color: var(--charcoal); margin: 0 0 6px; }
h3 { font-family: var(--serif); font-size: 12pt; font-weight: 700; color: var(--charcoal); margin: 16px 0 6px; }
h4 { font-size: 8.5pt; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 10px 0 4px; }
p { margin: 0 0 8px; }
.bar { width: 44px; height: 3px; background: var(--accent); margin: 8px 0 12px; }
.thesis { font-family: var(--serif); font-size: 10.5pt; line-height: 1.55; color: var(--charcoal);
          padding-bottom: 9px; border-bottom: 1px solid var(--charcoal); margin-bottom: 12px; }
.note { border-top: 1px solid var(--charcoal); border-bottom: 1px solid var(--rule); padding: 6px 0; margin: 10px 0; font-size: 9pt; }
.mono { font-family: var(--mono); font-size: 8.5pt; }
.small { font-size: 9pt; }
.muted { color: var(--muted); }
.nowrap { white-space: nowrap; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; align-items: start; }
.three { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; align-items: start; }
ul.tight { margin: 0; padding-left: 16px; }
ul.tight li { margin: 0 0 3px; }

/* ---------------- KPI strip ---------------- */
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); border-top: 1.5px solid var(--charcoal);
        border-bottom: 1px solid var(--rule); margin: 4px 0 14px; }
.kpi { padding: 7px 10px 8px 0; }
.kpi + .kpi { padding-left: 10px; border-left: 1px solid var(--rule); }
.kpi small { display: block; font-family: var(--mono); font-size: 8pt; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
.kpi strong { font-family: var(--serif); font-size: 17pt; color: var(--charcoal); line-height: 1.2; }
.kpi em { font-style: normal; font-size: 8.5pt; color: var(--muted); display: block; }

/* ---------------- Status markers ---------------- */
.st { font-family: var(--mono); font-size: 8pt; font-weight: 600; text-transform: uppercase; letter-spacing: .03em; white-space: nowrap; }
.st.broken { color: var(--crimson); }
.st.risk { color: var(--amber); }
.st.pass { color: var(--forest); }
.st.unchecked { color: var(--slate); }
.meter { display: inline-block; width: 52px; height: 5px; background: #ececea; vertical-align: middle; margin-left: 6px; }
.meter i { display: block; height: 5px; }
.meter i.broken { background: var(--crimson); } .meter i.risk { background: var(--amber); } .meter i.pass { background: var(--forest); }

.passing { border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); padding: 5px 0; margin: 8px 0 12px;
           font-size: 8.8pt; display: flex; gap: 10px; align-items: baseline; }
.passing b { font-family: var(--mono); font-size: 8pt; font-weight: 600; color: var(--forest); white-space: nowrap; }

/* ---------------- Tables ---------------- */
table { width: 100%; border-collapse: collapse; margin: 6px 0 13px; font-size: 8.8pt; }
thead { display: table-header-group; }
thead th { text-align: left; font-size: 8pt; font-weight: 700; text-transform: uppercase; letter-spacing: .05em;
           color: var(--charcoal); padding: 6px 5px; border-top: 1.5px solid var(--charcoal); border-bottom: 1.5px solid var(--charcoal); }
tbody td { padding: 5px 5px; border-bottom: 1px solid var(--rule); vertical-align: top; overflow-wrap: anywhere; }
tbody tr:last-child td { border-bottom: 1.5px solid var(--charcoal); }
td.num, th.num { text-align: right; }

/* ---------------- Finding (six-part) ---------------- */
.finding { border-top: 1.5px solid var(--charcoal); border-left: 3px solid var(--rule); padding: 8px 0 4px 11px; margin: 12px 0 16px; }
.finding[data-triage="broken"] { border-left-color: var(--crimson); }
.finding[data-triage="risk"] { border-left-color: var(--amber); }
.f-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.f-meta { font-family: var(--mono); font-size: 8pt; color: var(--muted); margin-bottom: 3px; }
.f-meta b { color: var(--charcoal); font-weight: 600; }
.f-title { font-family: var(--serif); font-size: 11.2pt; font-weight: 700; color: var(--charcoal); margin: 1px 0 6px; line-height: 1.3; }
.f-scope { font-family: var(--mono); font-size: 8pt; color: var(--muted); white-space: nowrap; }
.f-top { break-inside: avoid; }
.part { display: flex; gap: 12px; font-size: 9.2pt; padding: 4px 0 5px; border-bottom: 1px solid var(--rule); }
.part.last { border-bottom: 0; }
.part > b { flex: 0 0 86px; font-family: var(--mono); font-size: 8pt; font-weight: 500; text-transform: uppercase; color: var(--muted); padding-top: 2px; }
.part > div { flex: 1; min-width: 0; }
.ev { margin: 4px 0 0; padding: 0; list-style: none; }
.ev li { font-size: 8.6pt; padding: 3px 0 3px 8px; border-left: 2px solid var(--rule); margin: 0 0 3px; }
.ev li .src { font-family: var(--mono); font-size: 8pt; color: var(--muted); }
.ev li q { quotes: "“" "”"; }
details.code { margin-top: 6px; }
details.code summary { font-family: var(--mono); font-size: 8pt; font-weight: 500; color: var(--accent); cursor: pointer; }
pre.snip { margin: 4px 0 0; padding: 7px 9px; background: var(--code-bg); border-left: 2px solid var(--charcoal);
           font-family: var(--mono); font-size: 8pt; line-height: 1.45; color: var(--charcoal); white-space: pre-wrap; overflow-wrap: anywhere; }
.withheld { font-size: 8.6pt; color: var(--muted); font-style: italic; margin-top: 4px; }
.figure { margin: 8px 0 12px; }
.figure img { display: block; width: 100%; max-height: 85mm; object-fit: cover; object-position: top;
              border: 1px solid var(--rule); }
.figure.thumb img { width: 62mm; max-height: 46mm; }
.figure figcaption, .figure .cap { font-size: 8.2pt; color: var(--muted); margin-top: 3px; }

/* ---------------- Contents ---------------- */
ol.toc { list-style: none; padding: 0; margin: 8px 0 12px; border-top: 1.5px solid var(--charcoal); border-bottom: 1.5px solid var(--charcoal); }
ol.toc li { display: flex; justify-content: space-between; align-items: baseline; padding: 5px 0; border-bottom: 1px solid var(--rule); font-size: 9.4pt; }
ol.toc li:last-child { border-bottom: 0; }
a { color: inherit; text-decoration: none; }
ol.toc a { text-decoration: none; color: var(--charcoal); font-weight: 600; }
ol.toc .sub { display: block; font-weight: 400; font-size: 8.4pt; color: var(--muted); }
ol.toc .pg { font-family: var(--mono); font-size: 9pt; font-weight: 600; color: var(--charcoal); padding-left: 12px; }

/* ---------------- Page dossiers ---------------- */
.dossier { border-top: 1.5px solid var(--charcoal); padding-top: 6px; margin: 10px 0 14px; }
.dossier .d-head { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }
.dossier .d-path { font-family: var(--mono); font-size: 9.5pt; font-weight: 600; color: var(--charcoal); overflow-wrap: anywhere; }
.dossier dl { display: grid; grid-template-columns: 92px 1fr 92px 1fr; gap: 3px 10px; font-size: 8.8pt; margin: 6px 0 0; }
.dossier dt { font-family: var(--mono); font-size: 8pt; color: var(--muted); text-transform: uppercase; }
.dossier dd { margin: 0; overflow-wrap: anywhere; }
.dossier dd.wide { grid-column: span 3; }

/* ---------------- Glossary ---------------- */
.gloss { column-count: 2; column-gap: 22px; margin-top: 6px; }
.gloss div { break-inside: avoid; margin-bottom: 8px; }
.gloss b { font-family: var(--serif); font-size: 9.5pt; color: var(--charcoal); }
.gloss p { font-size: 8.8pt; line-height: 1.45; margin: 1px 0 0; }
"""
