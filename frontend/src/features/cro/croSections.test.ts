import { describe, expect, it } from 'vitest';
import { toLogicalPath } from '@/app/projectScope';
import { resolveCroSectionFromPath } from './croSections';
import { resolveSeoSectionFromPath, SEO_SECTIONS } from '@/features/seo/seoSections';
import { resolveGeoSectionFromPath } from '@/features/geo/geoSections';
import { resolveAeoSectionFromPath } from '@/features/aeo/aeoSections';
import { resolveCopySectionFromPath } from '@/features/copywriting/copySections';

// Section tabs are chosen from the path inside the project; pages pass useLogicalLocation().pathname.
describe('section tabs under project URLs', () => {
  it('resolves engine sections from /p/:projectId URLs', () => {
    expect(resolveCroSectionFromPath(toLogicalPath('/p/prj_1/cro/pages'))).toBe('pages');
    expect(resolveCroSectionFromPath(toLogicalPath('/p/prj_1/cro/experiments'))).toBe('experiments');
    const seo = SEO_SECTIONS.find((s) => s.path !== '/seo')!;
    expect(resolveSeoSectionFromPath(toLogicalPath(`/p/prj_1${seo.path}`))).toBe(seo.id);
    expect(resolveGeoSectionFromPath(toLogicalPath('/p/prj_1/geo'))).toBe(resolveGeoSectionFromPath('/geo'));
    expect(resolveAeoSectionFromPath(toLogicalPath('/p/prj_1/aeo'))).toBe(resolveAeoSectionFromPath('/aeo'));
    expect(resolveCopySectionFromPath(toLogicalPath('/p/prj_1/copywriting'))).toBe(resolveCopySectionFromPath('/copywriting'));
  });
});
