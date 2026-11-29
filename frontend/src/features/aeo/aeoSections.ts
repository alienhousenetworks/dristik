export type AeoSectionId =
  | 'overview'
  | 'readiness'
  | 'answerability'
  | 'questions'
  | 'snippets'
  | 'content-gaps'
  | 'answer-library'
  | 'structure'
  | 'structured-data'
  | 'extractability'
  | 'search-intent'
  | 'entities'
  | 'competitors'
  | 'recommendations'
  | 'history'
  | 'exports';

export interface AeoSectionMeta {
  id: AeoSectionId;
  number: string | null;
  label: string;
  subtitle: string;
  path: string;
  findingKeywords: string[];
}

export const AEO_SECTIONS: AeoSectionMeta[] = [
  {
    id: 'overview',
    number: '01',
    label: 'Overview',
    subtitle: 'AEO readiness summary, answer coverage, and high-priority issues',
    path: '/aeo',
    findingKeywords: ['aeo', 'answer', 'faq', 'snippet', 'extract', 'schema'],
  },
  {
    id: 'readiness',
    number: '02',
    label: 'Readiness',
    subtitle: 'Deterministic checks for structure, headings, crawlability, and metadata',
    path: '/aeo/readiness',
    findingKeywords: ['readiness', 'crawl', 'index', 'heading', 'meta', 'aeo'],
  },
  {
    id: 'answerability',
    number: '03',
    label: 'Answerability',
    subtitle: 'Direct, complete, understandable answers to buyer and search questions',
    path: '/aeo/answerability',
    findingKeywords: ['answer', 'completeness', 'direct', 'ambiguous'],
  },
  {
    id: 'questions',
    number: '04',
    label: 'Questions & Answers',
    subtitle: 'Question-to-page mapping with actual extracted page answers (not AI RAG)',
    path: '/aeo/questions',
    findingKeywords: ['question', 'answer', 'mapping'],
  },
  {
    id: 'snippets',
    number: '05',
    label: 'Snippets & FAQ',
    subtitle: 'FAQ blocks, concise answer passages, and featured-snippet readiness',
    path: '/aeo/snippets',
    findingKeywords: ['faq', 'snippet', 'voice', 'conversational'],
  },
  {
    id: 'content-gaps',
    number: '06',
    label: 'Content Gaps',
    subtitle: 'Unanswered questions, incomplete answers, and competing pages',
    path: '/aeo/content-gaps',
    findingKeywords: ['gap', 'unanswered', 'missing', 'outdated', 'competing'],
  },
  {
    id: 'answer-library',
    number: '07',
    label: 'Answer Library',
    subtitle: 'Audit-extracted and recommended answers with source pages and evidence',
    path: '/aeo/answer-library',
    findingKeywords: ['answer', 'fact', 'evidence'],
  },
  {
    id: 'structure',
    number: '08',
    label: 'Content Structure',
    subtitle: 'Heading hierarchy, definitions, lists, and section organization',
    path: '/aeo/structure',
    findingKeywords: ['heading', 'h1', 'hierarchy', 'structure', 'outline'],
  },
  {
    id: 'structured-data',
    number: '09',
    label: 'Structured Data',
    subtitle: 'JSON-LD validation, detected schema types, and page-to-schema consistency',
    path: '/aeo/structured-data',
    findingKeywords: ['schema', 'json-ld', 'structured', 'microdata', 'faqpage'],
  },
  {
    id: 'extractability',
    number: '10',
    label: 'Extractability',
    subtitle: 'Passage-level extractability, factual density, and DOM rendering parity',
    path: '/aeo/extractability',
    findingKeywords: ['extract', 'passage', 'render', 'dom', 'self-contained'],
  },
  {
    id: 'search-intent',
    number: '11',
    label: 'Search Intent',
    subtitle: 'Informational, commercial, transactional, and navigational intent alignment',
    path: '/aeo/search-intent',
    findingKeywords: ['intent', 'funnel', 'mismatch'],
  },
  {
    id: 'entities',
    number: '12',
    label: 'Topic & Entity Coverage',
    subtitle: 'Topic completeness, named entities, and supporting contextual claims',
    path: '/aeo/entities',
    findingKeywords: ['entity', 'topic', 'topical', 'claim', 'glossary'],
  },
  {
    id: 'competitors',
    number: '13',
    label: 'Competitor Answers',
    subtitle: 'Compare competitor answer coverage and quality on the same question set',
    path: '/aeo/competitors',
    findingKeywords: ['competitor', 'bakeoff', 'rival'],
  },
  {
    id: 'recommendations',
    number: '14',
    label: 'Recommendations',
    subtitle: 'Prioritized AEO remediation actions with evidence and affected pages',
    path: '/aeo/recommendations',
    findingKeywords: ['aeo', 'answer', 'faq', 'schema', 'extract'],
  },
  {
    id: 'history',
    number: '15',
    label: 'Audit History',
    subtitle: 'Historical AEO pillar scorecards and formula-versioned snapshots',
    path: '/aeo/history',
    findingKeywords: [],
  },
  {
    id: 'exports',
    number: null,
    label: 'Exports',
    subtitle: 'Download AEO Master Reports (HTML/JSON/PDF) and 5 certified CSV deliverables',
    path: '/aeo/exports',
    findingKeywords: [],
  },
];

export const AEO_SECTION_BY_ID: Record<AeoSectionId, AeoSectionMeta> = Object.fromEntries(
  AEO_SECTIONS.map((s) => [s.id, s]),
) as Record<AeoSectionId, AeoSectionMeta>;

export function resolveAeoSectionFromPath(
  pathname: string,
  fallback: AeoSectionId = 'overview',
): AeoSectionId {
  const clean = pathname.replace(/\/+$/, '') || '/aeo';
  const exact = AEO_SECTIONS.find((s) => s.path === clean);
  return exact ? exact.id : fallback;
}
