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
  --canvas: #ecebe8;
  --charcoal: #1f1f1f;
  --ink: #2b2b2b;
  --muted: #6b6b6b;
  --rule: #d9d9d9;
  --hair: #e6e6e6;
  --tint: #f5f3f0;
  --accent: __ACCENT__;
  --accent-deep: __ACCENT_DEEP__;
  --alert: #a32020;
  --crimson: #a32020;
  --amber: #b45309;
  --serif: Georgia, 'Source Serif 4', Charter, 'Times New Roman', serif;
  --sans: 'Helvetica Neue', Helvetica, Arial, 'Source Sans 3', sans-serif;
  --mono: Menlo, Consolas, 'IBM Plex Mono', 'Liberation Mono', monospace;
}
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  margin: 0; background: var(--paper); color: var(--ink);
  font-family: var(--serif); font-size: 10pt; line-height: 1.55;
  font-variant-numeric: tabular-nums lining-nums; -webkit-font-smoothing: antialiased;
}
a { color: inherit; text-decoration: none; }

/* ---------------- Page geometry ---------------- */
@page { size: A4 portrait; margin: 22mm 20mm 22mm 20mm; }
@page cover { margin: 0; }
.cover { page: cover; }
.chapter { break-before: page; }
.chapter.first { break-before: auto; }
h2, h3, h4, .f-top { break-after: avoid; break-inside: avoid; }
tr, figure, .dossier, .kpi, .evidence p, pre { break-inside: avoid; }
p { orphans: 3; widows: 3; }
.anchor { font-size: 1px; line-height: 1px; color: #ffffff; display: block; height: 1px; overflow: hidden; }

/* ---------------- Screen preview (no toolbar; the page is the book) ---------------- */
@media screen {
  body { background: var(--canvas); }
  .sheet { max-width: 210mm; margin: 28px auto; background: var(--paper);
           box-shadow: 0 1px 10px rgba(0,0,0,.08); padding: 22mm 20mm; }
  .cover { min-height: 297mm; margin: -22mm -20mm 0 -20mm; }
  .chapter { margin: 22mm -20mm 0; padding: 22mm 20mm 0; border-top: 10px solid var(--canvas); }
}
@media print { .sheet { padding: 0; } }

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


/* ---------------- Chapter opener (PwC style) ---------------- */
.kicker { font-family: var(--serif); font-style: italic; font-size: 9.5pt; color: var(--muted); margin: 0 0 4px; }
.cover .kicker { font-family: var(--sans); font-style: normal; font-size: 8.5pt; font-weight: 700;
                 text-transform: uppercase; letter-spacing: .08em; color: var(--accent); }
.chapter > .kicker { border-top: 1px solid var(--accent); padding-top: 7px; width: 62%;
                     text-transform: none; letter-spacing: 0; font-weight: 400; font-family: var(--serif); font-style: italic; color: var(--muted); font-size: 9.5pt; }
h2 { font-family: var(--serif); font-style: italic; font-weight: 400; font-size: 25pt; line-height: 1.15;
     color: var(--charcoal); margin: 0; letter-spacing: -.01em; }
.bar { width: 62%; height: 0; border-bottom: 1.5px dotted var(--accent); margin: 8px 0 18px; }
h3 { font-family: var(--serif); font-style: italic; font-weight: 700; font-size: 12.5pt; line-height: 1.3;
     color: var(--accent); margin: 22px 0 7px; }
h4 { font-family: var(--serif); font-weight: 700; font-size: 10pt; color: var(--charcoal); margin: 14px 0 5px; }
p { margin: 0 0 8px; }
.thesis { font-size: 11pt; line-height: 1.6; color: var(--charcoal); margin: 0 0 16px; }
.note { background: var(--tint); padding: 9px 12px; margin: 12px 0; font-size: 9.4pt; line-height: 1.5; }
.note b { color: var(--charcoal); }
.small { font-size: 9pt; }
.muted { color: var(--muted); }
.mono { font-family: inherit; font-variant-numeric: tabular-nums; }
.nowrap { white-space: nowrap; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 9mm; align-items: start; }
.three { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7mm; align-items: start; }
.three h4 { margin-top: 2px; }
ul.tight, ol.steps, ul.steps { margin: 2px 0 8px; padding-left: 18px; }
ul.tight li, ol.steps li, ul.steps li { margin: 0 0 3px; }
ul.tight li::marker, ul.steps li::marker { color: var(--accent); }
.passing { font-size: 9pt; color: var(--muted); margin: 6px 0 10px; }
.passing b { color: var(--ink); font-weight: 700; }
.sub-findings { font-family: var(--sans); font-size: 8.6pt; color: var(--muted); margin: 14px 0 0; }

/* ---------------- Key figures (no boxes) ---------------- */
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6mm; margin: 4px 0 16px; }
.kpi small { display: block; font-family: var(--sans); font-size: 8pt; color: var(--muted); }
.kpi strong { display: block; font-family: var(--sans); font-weight: 300; font-size: 21pt; color: var(--charcoal); line-height: 1.2; }
.kpi em { display: block; font-style: normal; font-family: var(--sans); font-size: 8pt; color: var(--muted); }

/* ---------------- Status words (colour only for broken) ---------------- */
.st { font-family: var(--sans); font-size: 8.6pt; white-space: nowrap; color: var(--muted); }
.st.broken { color: var(--alert); font-weight: 700; }
.st.risk { color: var(--ink); }

/* ---------------- Tables: quiet, sentence case ---------------- */
table { width: 100%; border-collapse: collapse; margin: 6px 0 14px; font-family: var(--sans); font-size: 8.8pt; line-height: 1.45; }
thead { display: table-header-group; }
thead th { text-align: left; font-weight: 700; font-size: 8.4pt; color: var(--charcoal); padding: 5px 6px 5px 0;
           border-bottom: 1px solid var(--charcoal); vertical-align: bottom; }
tbody td { padding: 5px 6px 5px 0; border-bottom: 0.5px solid var(--hair); vertical-align: top; overflow-wrap: anywhere; }
tbody tr:last-child td { border-bottom: 1px solid var(--rule); }
td b { font-weight: 700; color: var(--charcoal); }

/* ---------------- Finding entries ---------------- */
.finding { border-top: 1px dotted var(--accent); padding-top: 9px; margin: 14px 0 16px; }
.f-title { font-family: var(--serif); font-style: italic; font-weight: 700; font-size: 11pt; line-height: 1.35;
           color: var(--charcoal); margin: 0 0 3px; }
.f-id { font-family: var(--sans); font-style: normal; font-weight: 700; font-size: 8.6pt; color: var(--accent); margin-right: 4px; }
.f-meta { font-family: var(--sans); font-size: 8.4pt; color: var(--muted); margin: 0 0 7px; }
.finding > p { font-size: 9.8pt; }
.finding > p b { color: var(--charcoal); }
.evidence { background: var(--tint); padding: 7px 11px 4px; margin: 4px 0 9px; }
.ev-head { font-family: var(--sans); font-size: 8.2pt; font-weight: 700; color: var(--charcoal); margin: 0 0 3px; }
.ev-line { font-family: var(--sans); font-size: 8.6pt; line-height: 1.45; margin: 0 0 4px; }
.ev-line i { color: var(--muted); font-style: normal; }
pre.snip { margin: 2px 0 6px; padding: 6px 8px; background: #ebe8e3; font-family: var(--mono); font-size: 7.8pt;
           line-height: 1.45; color: var(--charcoal); white-space: pre-wrap; overflow-wrap: anywhere; }
figure { margin: 6px 0 10px; }
.figure img { display: block; width: 100%; max-height: 85mm; object-fit: cover; object-position: top; border: 0.5px solid var(--rule); }
.figure.thumb img { width: 64mm; max-height: 46mm; }
.figure.heat img { max-height: 150mm; width: auto; max-width: 100%; margin: 0 auto; object-fit: contain; }
figcaption { font-family: var(--sans); font-size: 8pt; color: var(--muted); margin-top: 3px; }

/* ---------------- Contents ---------------- */
ol.toc { list-style: none; padding: 0; margin: 6px 0 12px; }
ol.toc li { display: flex; justify-content: space-between; align-items: baseline; padding: 6px 0; border-bottom: 1px dotted var(--rule); }
ol.toc a { font-weight: 700; color: var(--charcoal); }
ol.toc .sub { display: block; font-weight: 400; font-size: 8.8pt; color: var(--muted); }
ol.toc .pg { font-size: 10pt; color: var(--accent); padding-left: 12px; }

/* ---------------- Page dossiers ---------------- */
.dossier { border-top: 1px dotted var(--accent); padding-top: 7px; margin: 10px 0 14px; }
.dossier .d-head { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }
.dossier .d-path { font-weight: 700; font-style: italic; color: var(--charcoal); overflow-wrap: anywhere; }
.dossier .d-head .mono { font-family: var(--sans); font-size: 8.4pt; color: var(--muted); }
.dossier dl { display: grid; grid-template-columns: 26mm 1fr 26mm 1fr; gap: 3px 10px; font-family: var(--sans); font-size: 8.8pt; margin: 6px 0 0; }
.dossier dt { color: var(--muted); }
.dossier dd { margin: 0; overflow-wrap: anywhere; }
.dossier dd.wide { grid-column: span 3; }

/* ---------------- Issue register & hypotheses ---------------- */
.issue { border-top: 1px dotted var(--rule); padding-top: 7px; margin: 10px 0 12px; }
.issue .f-title { font-size: 10pt; }
.issue > p { font-family: var(--sans); font-size: 8.8pt; line-height: 1.5; margin: 0 0 4px; }
.issue > p b { color: var(--charcoal); }
table.dense { font-size: 8pt; margin-top: 3px; }
table.dense td { padding: 3px 6px 3px 0; }
.finding.hypothesis { border-top: 1px dashed var(--muted); }
.finding.hypothesis .f-id { color: var(--muted); }
.hyp-flag { font-family: var(--sans); font-size: 8pt; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
            color: var(--muted); border: 1px solid var(--rule); padding: 1px 5px; margin-left: 4px; }
.ai-mark { font-family: var(--sans); font-size: 7.8pt; font-weight: 700; color: var(--accent); letter-spacing: .03em; }

/* ---------------- Glossary ---------------- */
.gloss { column-count: 2; column-gap: 9mm; margin-top: 6px; }
.gloss div { break-inside: avoid; margin-bottom: 9px; border-bottom: 1px dotted var(--accent); padding-bottom: 6px; }
.gloss b { font-style: italic; color: var(--accent); }
.gloss p { font-size: 9pt; line-height: 1.45; margin: 2px 0 0; }
"""
