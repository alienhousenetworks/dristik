import { describe, expect, it } from 'vitest';
import {
  readAeoScore,
  readCategoryEntries,
  readCroScore,
  readGeoScore,
  readSeoOnPage,
  readSeoScore,
  readSeoTechnical,
} from './pillarScores';

const storedReport = {
  honest_scores: {
    google_score: 66.1,
    ai_readiness_score: 64.5,
    ai_visibility_score: null,
  },
  scores: {
    seo_score: null,
    geo_score: null,
    aeo_score: null,
    cro_score: null,
    website_geo_readiness_score: null,
    aeo_readiness_score: null,
    category_scores: {
      TECHNICAL_SEO: { score: 63.3, status: 'PARTIAL' },
      ON_PAGE_SEO: { score: 69.8, status: 'PARTIAL' },
      GEO: { score: 63.1, status: 'MEASURED' },
      AI_SEARCH: { score: null, status: 'NOT_MEASURED' },
      UX_CONVERSION: { score: 66.7, status: 'PARTIAL' },
    },
  },
  cro_audit: { overall_cro_score: 67.9 },
  geo_readiness: { extractability_score: 63.1 },
  aeo_intelligence: { status: 'MEASURED' },
};

describe('pillar score readers', () => {
  it('reads stored category objects and honest scores', () => {
    expect(readSeoScore(storedReport)).toBe(66.1);
    expect(readSeoTechnical(storedReport)).toBe(63.3);
    expect(readSeoOnPage(storedReport)).toBe(69.8);
    expect(readGeoScore(storedReport)).toBe(63.1);
    expect(readAeoScore(storedReport)).toBe(64.5);
    expect(readCroScore(storedReport)).toBe(67.9);
  });

  it('still accepts the flat lowercase fixture used by workspace tests', () => {
    const flat = { category_scores: { technical_seo: 84, on_page_seo: 78 } };
    expect(readSeoTechnical(flat)).toBe(84);
    expect(readSeoOnPage(flat)).toBe(78);
  });

  it('keeps an unmeasured category null, including a null nested score', () => {
    expect(readCategoryEntries(storedReport).find(([key]) => key === 'AI_SEARCH')?.[1]).toBeNull();
    expect(readGeoScore({})).toBeNull();
    expect(readAeoScore({ honest_scores: { ai_visibility_score: null } })).toBeNull();
  });

  it('does not treat live AI visibility as the GEO score', () => {
    expect(
      readGeoScore({
        honest_scores: { ai_visibility_score: 12 },
        scores: { category_scores: { GEO: { score: 40, status: 'MEASURED' } } },
      }),
    ).toBe(40);
  });
});
