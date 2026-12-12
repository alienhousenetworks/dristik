import { describe, expect, it } from 'vitest';
import { isProjectScoped, parseProjectUrl, switchProjectUrl, toLogicalPath, toProjectPath } from './projectScope';

describe('isProjectScoped', () => {
  it.each([
    '/dashboard',
    '/dashboard/alerts',
    '/seo/keyword-research',
    '/geo',
    '/audits/run_1/overview',
    '/reports/run_1',
    '/findings?severity=high',
    '/bi#saved',
  ])('%s belongs to a project', (p) => expect(isProjectScoped(p)).toBe(true));

  it.each([
    '/projects',
    '/projects/prj_1',
    '/dashboard/portfolio',
    '/integrations/center',
    '/agents/providers',
    '/organisation/sso',
    '/billing',
    '/login',
    '/r/bi/tok',
    'https://example.com/seo',
    '//evil.example/seo',
    'seo',
    '/seoextra',
  ])('%s is not project scoped', (p) => expect(isProjectScoped(p)).toBe(false));
});

describe('toProjectPath', () => {
  it('prefixes project paths and keeps query and hash', () => {
    expect(toProjectPath('/seo/keyword-research?kw=a#top', 'prj_1')).toBe('/p/prj_1/seo/keyword-research?kw=a#top');
  });
  it('leaves workspace paths, prefixed URLs and missing projects alone', () => {
    expect(toProjectPath('/billing', 'prj_1')).toBe('/billing');
    expect(toProjectPath('/p/prj_2/seo', 'prj_1')).toBe('/p/prj_2/seo');
    expect(toProjectPath('/seo', null)).toBe('/seo');
  });
  it('encodes project ids', () => {
    expect(toProjectPath('/seo', 'a b')).toBe('/p/a%20b/seo');
  });
});

describe('parseProjectUrl / toLogicalPath', () => {
  it('parses project URLs', () => {
    expect(parseProjectUrl('/p/prj_1/audits/run_9?x=1')).toEqual({ projectId: 'prj_1', path: '/audits/run_9', suffix: '?x=1' });
    expect(parseProjectUrl('/p/prj_1')).toEqual({ projectId: 'prj_1', path: '/dashboard', suffix: '' });
    expect(parseProjectUrl('/projects')).toBeNull();
    expect(parseProjectUrl('/p/%E0%A4%A')).toBeNull();
  });
  it('strips the project', () => {
    expect(toLogicalPath('/p/prj_1/geo/brand-vault#x')).toBe('/geo/brand-vault#x');
    expect(toLogicalPath('/billing')).toBe('/billing');
  });
});

describe('switchProjectUrl', () => {
  it('keeps the page when switching', () => {
    expect(switchProjectUrl('/p/a/seo/keyword-research?kw=x', 'b')).toBe('/p/b/seo/keyword-research');
  });
  it('falls back to the list for record pages', () => {
    expect(switchProjectUrl('/p/a/audits/run_1/overview', 'b')).toBe('/p/b/audits');
    expect(switchProjectUrl('/p/a/reports/run_1', 'b')).toBe('/p/b/reports');
    expect(switchProjectUrl('/p/a/findings/f_1', 'b')).toBe('/p/b/findings');
    expect(switchProjectUrl('/p/a/execution/run_1', 'b')).toBe('/p/b/audits');
  });
  it('keeps list pages that look like records', () => {
    expect(switchProjectUrl('/p/a/audits/compare', 'b')).toBe('/p/b/audits/compare');
    expect(switchProjectUrl('/p/a/findings/critical', 'b')).toBe('/p/b/findings/critical');
  });
  it('opens the project home from workspace pages', () => {
    expect(switchProjectUrl('/billing', 'b')).toBe('/p/b/dashboard');
  });
  it('sends CRO records to their list when switching project', () => {
    expect(switchProjectUrl('/p/a/cro/experiments/CRO-EXP-1', 'b')).toBe('/p/b/cro/experiments');
    expect(switchProjectUrl('/p/a/cro/experiments/new', 'b')).toBe('/p/b/cro/experiments/new');
    expect(switchProjectUrl('/p/a/cro/audits/cro_audit_1', 'b')).toBe('/p/b/cro/history');
  });
});
