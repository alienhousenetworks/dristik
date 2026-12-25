export type CopySectionId =
  | 'overview'
  | 'inputs'
  | 'sections'
  | 'serp'
  | 'answer'
  | 'conversion'
  | 'voice'
  | 'issues'
  | 'observations';

export interface CopySectionMeta {
  id: CopySectionId;
  number: string;
  label: string;
  subtitle: string;
  path: string;
  /** Registered copywriting specialist that owns this output, if any. */
  agent?: string;
}

export const COPY_SECTIONS: CopySectionMeta[] = [
  { id: 'overview', number: '01', label: 'Overview', subtitle: 'Copywriting coverage across audited pages', path: '/copywriting' },
  { id: 'inputs', number: '02', label: 'Analysis Inputs', subtitle: 'SEO, AEO, GEO, CRO and competitor evidence the copywriter read', path: '/copywriting/inputs' },
  { id: 'sections', number: '03', label: 'Section Rewrites', subtitle: 'Section-by-section AI rewrites traced to findings', path: '/copywriting/sections', agent: 'copywriting.section.v3' },
  { id: 'serp', number: '04', label: 'SERP Copy', subtitle: 'Title, meta description and H1', path: '/copywriting/serp', agent: 'copywriting.seo.v3' },
  { id: 'answer', number: '05', label: 'Answer & GEO Copy', subtitle: 'Citation snippets and FAQ copy for AI answers', path: '/copywriting/answer', agent: 'copywriting.geo.v3' },
  { id: 'conversion', number: '06', label: 'Conversion Copy', subtitle: 'Hook, hero, CTAs and supporting points', path: '/copywriting/conversion', agent: 'copywriting.cro.v3' },
  { id: 'voice', number: '07', label: 'Voice & Clarity', subtitle: 'Brand voice, clarity, persuasion and audience fit', path: '/copywriting/voice', agent: 'copywriting.clarity.v3' },
  { id: 'issues', number: '08', label: 'Copy Issues', subtitle: 'Copy problems detected across pages', path: '/copywriting/issues' },
  { id: 'observations', number: '09', label: 'Page Observations', subtitle: 'Measured page facts and the in-depth AI analysis', path: '/copywriting/observations' },
];

export const COPY_SECTION_BY_ID = Object.fromEntries(COPY_SECTIONS.map((s) => [s.id, s])) as Record<
  CopySectionId,
  CopySectionMeta
>;

export function resolveCopySectionFromPath(pathname: string, fallback: CopySectionId = 'overview'): CopySectionId {
  const normalized = pathname.replace(/\/+$/, '') || '/copywriting';
  return COPY_SECTIONS.find((s) => s.path === normalized)?.id ?? fallback;
}
