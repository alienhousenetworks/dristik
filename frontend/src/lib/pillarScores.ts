/**
 * Read SEO, GEO, AEO, and CRO numbers from a core audit report.
 * Stored category scores are objects (`TECHNICAL_SEO.score`), not flat
 * lowercase numbers. A missing measurement stays null. Never invent 0.
 */

export function asFiniteScore(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100) {
    return value;
  }
  if (value && typeof value === 'object' && 'score' in value) {
    const inner = (value as { score?: unknown }).score;
    if (typeof inner === 'number' && Number.isFinite(inner) && inner >= 0 && inner <= 100) {
      return inner;
    }
  }
  return null;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

function bagScore(bag: unknown, keys: string[]): number | null {
  const rec = asRecord(bag);
  if (!rec) return null;
  for (const key of keys) {
    for (const variant of [key, key.toUpperCase(), key.toLowerCase()]) {
      if (!(variant in rec)) continue;
      const score = asFiniteScore(rec[variant]);
      if (score !== null) return score;
    }
  }
  return null;
}

export function readPathScore(report: unknown, path: string[]): number | null {
  let current: unknown = report;
  for (const key of path) {
    const rec = asRecord(current);
    if (!rec || !(key in rec)) return null;
    current = rec[key];
  }
  return asFiniteScore(current);
}

/** Category map lives at `scores.category_scores` (objects) or a flat top-level map. */
export function readCategoryScore(report: unknown, ...keys: string[]): number | null {
  const rec = asRecord(report);
  const scores = asRecord(rec?.scores);
  return bagScore(rec?.category_scores, keys) ?? bagScore(scores?.category_scores, keys);
}

export function readCategoryEntries(report: unknown): Array<[string, number | null]> {
  const rec = asRecord(report);
  const scores = asRecord(rec?.scores);
  const merged = new Map<string, number | null>();
  for (const bag of [scores?.category_scores, rec?.category_scores]) {
    const entries = asRecord(bag);
    if (!entries) continue;
    for (const [key, value] of Object.entries(entries)) {
      const score = asFiniteScore(value);
      const previous = merged.get(key);
      if (previous === undefined || (previous === null && score !== null)) {
        merged.set(key, score);
      }
    }
  }
  return [...merged.entries()];
}

export function readSeoTechnical(report: unknown): number | null {
  return readCategoryScore(report, 'TECHNICAL_SEO', 'technical_seo');
}

export function readSeoOnPage(report: unknown): number | null {
  return readCategoryScore(report, 'ON_PAGE_SEO', 'on_page_seo');
}

/** Headline SEO score: honest Google score, then the technical category. */
export function readSeoScore(report: unknown): number | null {
  return readPathScore(report, ['honest_scores', 'google_score']) ?? readSeoTechnical(report);
}

/** On-page GEO category. Live AI visibility is a separate, often unmeasured number. */
export function readGeoScore(report: unknown): number | null {
  return (
    readPathScore(report, ['scores', 'website_geo_readiness_score']) ??
    readCategoryScore(report, 'GEO', 'geo') ??
    readPathScore(report, ['geo_readiness', 'extractability_score'])
  );
}

export function readAeoScore(report: unknown): number | null {
  return (
    readPathScore(report, ['scores', 'aeo_readiness_score']) ??
    readPathScore(report, ['aeo_intelligence', 'aeo_readiness_score']) ??
    readPathScore(report, ['honest_scores', 'ai_readiness_score']) ??
    readCategoryScore(report, 'AI_SEARCH', 'aeo')
  );
}

export function readCroScore(report: unknown): number | null {
  return (
    readPathScore(report, ['cro_audit', 'overall_cro_score']) ??
    readPathScore(report, ['scores', 'cro_score']) ??
    readCategoryScore(report, 'UX_CONVERSION', 'ux_conversion', 'cro')
  );
}
