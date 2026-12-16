export type GeoSectionId =
  | 'overview'
  | 'readiness'
  | 'visibility'
  | 'platforms'
  | 'prompts'
  | 'citations'
  | 'citation-gaps'
  | 'entities'
  | 'knowledge-graph'
  | 'competitors'
  | 'content-influence'
  | 'crawler-access'
  | 'source-authority'
  | 'sentiment'
  | 'share-of-voice'
  | 'platform-comparison'
  | 'recommendations'
  | 'changes'
  | 'experiments'
  | 'history';

/**
 * Which GEO measurement system a section belongs to.
 * - readiness: System A — deterministic, what the website makes available to AI systems.
 * - observed:  System B — live, what AI answer engines actually returned.
 * - shared:    Cross-system (overview, recommendations, history).
 */
export type GeoMeasurementSystem = 'readiness' | 'observed' | 'shared';

export interface GeoSectionMeta {
  id: GeoSectionId;
  number: string;
  label: string;
  subtitle: string;
  path: string;
  system: GeoMeasurementSystem;
}

export const GEO_SECTIONS: GeoSectionMeta[] = [
  { id: 'overview', number: '01', label: 'Overview', subtitle: 'GEO health and visibility summary', path: '/geo', system: 'shared' },
  { id: 'readiness', number: '02', label: 'Readiness (On-Page)', subtitle: 'Deterministic website readiness', path: '/geo/readiness', system: 'readiness' },
  { id: 'visibility', number: '03', label: 'Observed Visibility', subtitle: 'Actual AI answer observations', path: '/geo/visibility', system: 'observed' },
  { id: 'platforms', number: '04', label: 'Platforms', subtitle: 'ChatGPT, Gemini, Perplexity, Claude and more', path: '/geo/platforms', system: 'observed' },
  { id: 'prompts', number: '05', label: 'Prompts & Queries', subtitle: 'Prompt tracking and query coverage', path: '/geo/prompts', system: 'observed' },
  { id: 'citations', number: '06', label: 'Citations & Sources', subtitle: 'Citation collection and source analysis', path: '/geo/citations', system: 'observed' },
  { id: 'citation-gaps', number: '07', label: 'Citation Gaps', subtitle: 'Missing and lost citation opportunities', path: '/geo/citation-gaps', system: 'observed' },
  { id: 'entities', number: '08', label: 'Entity Intelligence', subtitle: 'Brand and entity recognition', path: '/geo/entities', system: 'readiness' },
  { id: 'knowledge-graph', number: '09', label: 'Knowledge Graph', subtitle: 'Entity relationships and consistency', path: '/geo/knowledge-graph', system: 'readiness' },
  { id: 'competitors', number: '10', label: 'Competitor Intelligence', subtitle: 'Competitor mentions and visibility', path: '/geo/competitors', system: 'observed' },
  { id: 'content-influence', number: '11', label: 'Content Influence', subtitle: 'Pages influencing AI answers', path: '/geo/content-influence', system: 'observed' },
  { id: 'crawler-access', number: '12', label: 'AI Crawler Access', subtitle: 'AI bot access and crawlability', path: '/geo/crawler-access', system: 'readiness' },
  { id: 'source-authority', number: '13', label: 'Source Authority', subtitle: 'External source and domain influence', path: '/geo/source-authority', system: 'observed' },
  { id: 'sentiment', number: '14', label: 'Sentiment & Context', subtitle: 'How brands are represented in answers', path: '/geo/sentiment', system: 'observed' },
  { id: 'share-of-voice', number: '15', label: 'Share of Voice', subtitle: 'Comparative AI mention visibility', path: '/geo/share-of-voice', system: 'observed' },
  { id: 'platform-comparison', number: '16', label: 'Platform Comparison', subtitle: 'Cross-engine performance', path: '/geo/platform-comparison', system: 'observed' },
  { id: 'recommendations', number: '17', label: 'Recommendations', subtitle: 'Prioritized GEO improvements', path: '/geo/recommendations', system: 'shared' },
  { id: 'changes', number: '18', label: 'Change Monitoring', subtitle: 'Visibility and readiness changes', path: '/geo/changes', system: 'shared' },
  { id: 'experiments', number: '19', label: 'Experiments', subtitle: 'Before-and-after tests of a change', path: '/geo/experiments', system: 'shared' },
  { id: 'history', number: '20', label: 'Audit History', subtitle: 'Historical GEO observations', path: '/geo/history', system: 'shared' },
];

export const GEO_SECTION_BY_ID: Record<GeoSectionId, GeoSectionMeta> = Object.fromEntries(
  GEO_SECTIONS.map((s) => [s.id, s]),
) as Record<GeoSectionId, GeoSectionMeta>;

/** Legacy paths from the previous 8-tab workspace, kept so old links still land somewhere sensible. */
const LEGACY_PATHS: Record<string, GeoSectionId> = {
  '/geo/live-citations': 'visibility',
};

export function resolveGeoSectionFromPath(
  pathname: string,
  fallback: GeoSectionId = 'overview',
): GeoSectionId {
  const normalized = pathname.replace(/\/+$/, '') || '/geo';
  const exact = GEO_SECTIONS.find((s) => s.path === normalized);
  if (exact) return exact.id;
  if (LEGACY_PATHS[normalized]) return LEGACY_PATHS[normalized];
  return fallback;
}

export const SYSTEM_LABEL: Record<GeoMeasurementSystem, string> = {
  readiness: 'System A · Readiness',
  observed: 'System B · Observed',
  shared: 'Cross-system',
};
