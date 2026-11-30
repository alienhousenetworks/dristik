export type SeoSectionId =
  | 'overview'
  | 'technical'
  | 'crawl'
  | 'indexation'
  | 'on-page'
  | 'keywords'
  | 'content-intent'
  | 'links'
  | 'website-map'
  | 'performance'
  | 'schema'
  | 'international'
  | 'media'
  | 'mobile'
  | 'security'
  | 'competitors'
  | 'backlinks'
  | 'sitemaps-robots'
  | 'changes'
  | 'issues'
  | 'history';

export interface SeoSectionMeta {
  id: SeoSectionId;
  number: string;
  label: string;
  subtitle: string;
  path: string;
  dimensionId?: string;
  findingKeywords: string[];
}

export const SEO_SECTIONS: SeoSectionMeta[] = [
  {
    id: 'overview',
    number: '01',
    label: 'Overview',
    subtitle: 'SEO health and KPIs',
    path: '/seo',
    findingKeywords: ['seo'],
  },
  {
    id: 'technical',
    number: '02',
    label: 'Technical SEO',
    subtitle: 'Technical diagnostics',
    path: '/seo/technical',
    dimensionId: 'technical_crawlability',
    findingKeywords: ['technical', 'http', 'redirect', 'status', '404', '5xx', 'host', 'render'],
  },
  {
    id: 'crawl',
    number: '03',
    label: 'Crawl & Pages',
    subtitle: 'Crawl inventory and URLs',
    path: '/seo/crawl/pages',
    dimensionId: 'technical_crawlability',
    findingKeywords: ['crawl', 'url', 'depth', 'discover', 'parameter'],
  },
  {
    id: 'indexation',
    number: '04',
    label: 'Indexation',
    subtitle: 'Index coverage and status',
    path: '/seo/indexation',
    dimensionId: 'indexation_canonicalization',
    findingKeywords: ['index', 'canonical', 'noindex', 'duplicate', 'soft 404'],
  },
  {
    id: 'on-page',
    number: '05',
    label: 'On-Page & Meta',
    subtitle: 'Content and metadata',
    path: '/seo/on-page',
    dimensionId: 'on_page_seo',
    findingKeywords: ['title', 'meta', 'description', 'heading', 'h1', 'on_page', 'on-page'],
  },
  {
    id: 'keywords',
    number: '06',
    label: 'Keywords & SERP',
    subtitle: 'Rankings and search visibility',
    path: '/seo/keywords',
    findingKeywords: ['keyword', 'serp', 'snippet', 'rank', 'query'],
  },
  {
    id: 'content-intent',
    number: '07',
    label: 'Search Intent & Content',
    subtitle: 'Content quality and intent',
    path: '/seo/content-intent',
    dimensionId: 'content_quality_intent',
    findingKeywords: ['content', 'intent', 'thin', 'topical', 'cannibal', 'readability', 'freshness'],
  },
  {
    id: 'links',
    number: '08',
    label: 'Links & Graph',
    subtitle: 'Internal and external links',
    path: '/seo/links',
    dimensionId: 'internal_linking_architecture',
    findingKeywords: ['link', 'anchor', 'orphan', 'depth', 'graph'],
  },
  {
    id: 'website-map',
    number: '08b',
    label: 'Website Map',
    subtitle: 'Site structure tree',
    path: '/seo/website-map',
    dimensionId: 'internal_linking_architecture',
    findingKeywords: ['orphan', 'depth', 'architecture', 'structure'],
  },
  {
    id: 'performance',
    number: '09',
    label: 'Performance',
    subtitle: 'Lab vs Field CWV',
    path: '/seo/performance',
    dimensionId: 'performance_mobile',
    findingKeywords: [
      'performance',
      'lcp',
      'cls',
      'inp',
      'ttfb',
      'speed',
      'cwv',
      'vitals',
      'render-blocking',
      'render blocking',
      'third-party',
      'script',
      'latency',
    ],
  },
  {
    id: 'schema',
    number: '10',
    label: 'Schema & Structured Data',
    subtitle: 'Rich results and validation',
    path: '/seo/schema',
    dimensionId: 'structured_data_entities',
    findingKeywords: ['schema', 'structured', 'json-ld', 'rich', 'entity'],
  },
  {
    id: 'international',
    number: '11',
    label: 'International SEO',
    subtitle: 'Hreflang and localization',
    path: '/seo/international',
    dimensionId: 'specialist_applicability',
    findingKeywords: ['hreflang', 'international', 'locale', 'lang', 'multilingual'],
  },
  {
    id: 'media',
    number: '12',
    label: 'Images & Media',
    subtitle: 'Image and media optimization',
    path: '/seo/media',
    findingKeywords: ['image', 'alt', 'media', 'webp', 'avif', 'video'],
  },
  {
    id: 'mobile',
    number: '13',
    label: 'Mobile SEO',
    subtitle: 'Mobile usability and rendering',
    path: '/seo/mobile',
    dimensionId: 'performance_mobile',
    findingKeywords: ['mobile', 'viewport', 'responsive', 'tap', 'device'],
  },
  {
    id: 'security',
    number: '14',
    label: 'Security & HTTPS',
    subtitle: 'Transport and security signals',
    path: '/seo/security',
    dimensionId: 'trust_authority_signals',
    findingKeywords: ['security', 'https', 'hsts', 'csp', 'header', 'ssl', 'tls', 'cookie', 'mixed'],
  },
  {
    id: 'competitors',
    number: '15',
    label: 'Competitor Intelligence',
    subtitle: 'Competitive organic analysis',
    path: '/seo/competitors',
    findingKeywords: ['competitor', 'parity', 'rival', 'gap'],
  },
  {
    id: 'backlinks',
    number: '16',
    label: 'Backlink Intelligence',
    subtitle: 'Referring domains and links',
    path: '/seo/backlinks',
    dimensionId: 'trust_authority_signals',
    findingKeywords: ['backlink', 'referring', 'authority', 'external link', 'disavow'],
  },
  {
    id: 'sitemaps-robots',
    number: '17',
    label: 'Sitemaps & Robots',
    subtitle: 'Discovery and crawl directives',
    path: '/seo/sitemaps-robots',
    dimensionId: 'technical_crawlability',
    findingKeywords: ['sitemap', 'robots', 'disallow', 'crawl-delay', 'orphan'],
  },
  {
    id: 'changes',
    number: '18',
    label: 'Change Monitoring',
    subtitle: 'SEO changes and regressions',
    path: '/seo/changes',
    findingKeywords: ['regression', 'drift', 'change', 'delta'],
  },
  {
    id: 'issues',
    number: '19',
    label: 'Issues & Opportunities',
    subtitle: 'Prioritized remediation',
    path: '/seo/issues',
    findingKeywords: ['seo'],
  },
  {
    id: 'history',
    number: '20',
    label: 'Audit History',
    subtitle: 'Historical comparisons',
    path: '/seo/history',
    findingKeywords: [],
  },
];

export const SEO_SECTION_BY_ID: Record<SeoSectionId, SeoSectionMeta> = Object.fromEntries(
  SEO_SECTIONS.map((s) => [s.id, s]),
) as Record<SeoSectionId, SeoSectionMeta>;

export function resolveSeoSectionFromPath(
  pathname: string,
  fallback: SeoSectionId = 'overview',
): SeoSectionId {
  const clean = pathname.replace(/\/+$/, '') || '/seo';
  const exact = SEO_SECTIONS.find((s) => s.path === clean);
  if (exact) return exact.id;
  if (clean.startsWith('/seo/crawl')) return 'crawl';
  return fallback;
}
