export type CroSectionId =
  | 'overview'
  | 'pages'
  | 'funnels'
  | 'elements'
  | 'friction'
  | 'wcag'
  | 'behavioural'
  | 'experiments'
  | 'opportunities'
  | 'checkout-lead'
  | 'mobile'
  | 'performance'
  | 'segments'
  | 'benchmarks'
  | 'recommendations'
  | 'history'
  | 'exports';

export type CroClassification =
  | 'STATIC'
  | 'STATIC / WCAG'
  | 'OBSERVED'
  | 'HYPOTHESIS'
  | 'STATIC + OBSERVED'
  | 'DELIVERABLES';

export interface CroSectionMeta {
  id: CroSectionId;
  number: string | null;
  label: string;
  subtitle: string;
  path: string;
  classification: CroClassification;
  findingKeywords: string[];
}

export const CRO_SECTIONS: CroSectionMeta[] = [
  {
    id: 'overview',
    number: '01',
    label: 'Overview',
    subtitle: 'Conversion health, friction points, WCAG status, and behavioural readiness',
    path: '/cro',
    classification: 'STATIC + OBSERVED',
    findingKeywords: ['cro', 'ux', 'conversion', 'copy', 'cta', 'form', 'wcag'],
  },
  {
    id: 'pages',
    number: '02',
    label: 'Pages & Copywriting',
    subtitle: 'Value proposition, messaging clarity, trust signals, and copy rewrite hypotheses',
    path: '/cro/pages',
    classification: 'HYPOTHESIS',
    findingKeywords: ['copy', 'headline', 'value', 'messaging', 'trust'],
  },
  {
    id: 'funnels',
    number: '03',
    label: 'Journeys & Funnels',
    subtitle: 'Observed funnel stages, entry/exit paths, and multi-step drop-off telemetry',
    path: '/cro/funnels',
    classification: 'OBSERVED',
    findingKeywords: ['funnel', 'journey', 'drop-off', 'step'],
  },
  {
    id: 'elements',
    number: '04',
    label: 'CTAs & Forms',
    subtitle: 'CTA placement, wording, touch targets, form fields, labels, and validation',
    path: '/cro/elements',
    classification: 'STATIC',
    findingKeywords: ['cta', 'form', 'button', 'input', 'label', 'autofill'],
  },
  {
    id: 'friction',
    number: '05',
    label: 'Friction Analysis',
    subtitle: 'Navigation obstacles, passive CTAs, form friction, and visual layout defects',
    path: '/cro/friction',
    classification: 'STATIC',
    findingKeywords: ['friction', 'navigation', 'visual', 'overflow', 'defect', 'ux'],
  },
  {
    id: 'wcag',
    number: '06',
    label: 'WCAG Accessibility',
    subtitle: 'WCAG 2.2 conformance, contrast, keyboard focus, labels, and semantic violations',
    path: '/cro/wcag',
    classification: 'STATIC / WCAG',
    findingKeywords: ['wcag', 'accessibility', 'contrast', 'aria', 'keyboard', 'alt'],
  },
  {
    id: 'behavioural',
    number: '07',
    label: 'Behavioural Analytics',
    subtitle: 'Observed clicks, scroll depth, sessions, and first-party event telemetry',
    path: '/cro/behavioural',
    classification: 'OBSERVED',
    findingKeywords: ['behaviour', 'behavior', 'analytics', 'event', 'session'],
  },
  {
    id: 'experiments',
    number: '08',
    label: 'Experiments',
    subtitle: 'A/B tests, hypotheses, variants, sample size, guardrails, and measured outcomes',
    path: '/cro/experiments',
    classification: 'OBSERVED',
    findingKeywords: ['experiment', 'ab_test', 'variant'],
  },
  {
    id: 'opportunities',
    number: '09',
    label: 'Conversion Opportunities',
    subtitle: 'Evidence-backed improvement hypotheses ranked by impact and effort',
    path: '/cro/opportunities',
    classification: 'HYPOTHESIS',
    findingKeywords: ['cro', 'conversion', 'opportunity', 'pricing'],
  },
  {
    id: 'checkout-lead',
    number: '10',
    label: 'Checkout & Lead Flow',
    subtitle: 'Lead capture forms, checkout steps, pricing transparency, and abandonment',
    path: '/cro/checkout-lead',
    classification: 'STATIC + OBSERVED',
    findingKeywords: ['checkout', 'lead', 'cart', 'pricing', 'form', 'payment'],
  },
  {
    id: 'mobile',
    number: '11',
    label: 'Mobile Experience',
    subtitle: 'Mobile viewport defects, touch targets, responsive forms, and keyboard inputs',
    path: '/cro/mobile',
    classification: 'STATIC',
    findingKeywords: ['mobile', 'viewport', 'touch', 'tap', 'responsive'],
  },
  {
    id: 'performance',
    number: '12',
    label: 'Performance & UX',
    subtitle: 'Core Web Vitals (Lab vs Field CrUX) and latency-driven conversion risks',
    path: '/cro/performance',
    classification: 'STATIC + OBSERVED',
    findingKeywords: ['performance', 'lcp', 'cls', 'inp', 'ttfb', 'speed'],
  },
  {
    id: 'segments',
    number: '13',
    label: 'Audience Segments',
    subtitle: 'Observed conversion differences across traffic sources, devices, and landing pages',
    path: '/cro/segments',
    classification: 'OBSERVED',
    findingKeywords: ['segment', 'audience', 'source', 'device'],
  },
  {
    id: 'benchmarks',
    number: '14',
    label: 'Conversion Benchmarks',
    subtitle: 'Historical conversion baselines and segment comparisons where observed data exists',
    path: '/cro/benchmarks',
    classification: 'OBSERVED',
    findingKeywords: ['benchmark', 'baseline'],
  },
  {
    id: 'recommendations',
    number: '15',
    label: 'Recommendations',
    subtitle: 'Prioritized CRO remediation tasks, supporting evidence, and validation criteria',
    path: '/cro/recommendations',
    classification: 'HYPOTHESIS',
    findingKeywords: ['cro', 'ux', 'conversion', 'cta', 'form', 'wcag', 'copy'],
  },
  {
    id: 'history',
    number: '16',
    label: 'Audit History',
    subtitle: 'Previous CRO audits, score changes, and remediation history',
    path: '/cro/history',
    classification: 'STATIC + OBSERVED',
    findingKeywords: [],
  },
  {
    id: 'exports',
    number: null,
    label: 'Exports',
    subtitle: 'Download CRO audit reports, findings, and copywriting deliverables',
    path: '/cro/exports',
    classification: 'DELIVERABLES',
    findingKeywords: [],
  },
];

export const CRO_SECTION_BY_ID: Record<CroSectionId, CroSectionMeta> = Object.fromEntries(
  CRO_SECTIONS.map((s) => [s.id, s]),
) as Record<CroSectionId, CroSectionMeta>;

export function resolveCroSectionFromPath(
  pathname: string,
  fallback: CroSectionId = 'overview',
): CroSectionId {
  const clean = pathname.replace(/\/+$/, '') || '/cro';
  const exact = CRO_SECTIONS.find((s) => s.path === clean);
  if (exact) return exact.id;
  if (clean === '/cro/browser-tests') return 'mobile';
  return fallback;
}
