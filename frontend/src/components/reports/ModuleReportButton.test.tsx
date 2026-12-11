import { render, screen } from '@testing-library/react';
import { ModuleReportButton } from './ModuleReportButton';
import { reportModule } from '@/features/ai-visibility/AiVisibilityPage';

test('links to the module PDF for download and for viewing', () => {
  render(<ModuleReportButton pid="prj_1" module="shopping" />);
  expect(screen.getByRole('link', { name: 'Download AI shopping report as PDF' })).toHaveAttribute(
    'href', '/api/v1/projects/prj_1/reports/modules/shopping?format=pdf&download=true');
  expect(screen.getByRole('link', { name: 'Open AI shopping report in a new tab' })).toHaveAttribute(
    'href', '/api/v1/projects/prj_1/reports/modules/shopping?format=pdf');
});

test('AI visibility picks the report for the screen group in view', () => {
  expect(reportModule('overview')).toBe('ai_visibility');
  expect(reportModule('src-domains')).toBe('sources');
  expect(reportModule('perc-trends')).toBe('perception');
  expect(reportModule('geo-countries')).toBe('regional');
  expect(reportModule('geo')).toBe('regional');
});

test.each([
  ['readiness', 'AI readiness'], ['ai_files', 'AI files'], ['geo_studio', 'GEO content & outreach'],
  ['attribution', 'revenue attribution'], ['backlinks', 'backlinks'],
] as const)('links to the %s module PDF', (module, label) => {
  render(<ModuleReportButton pid="prj_1" module={module} />);
  expect(screen.getByRole('link', { name: `Download ${label} report as PDF` })).toHaveAttribute(
    'href', `/api/v1/projects/prj_1/reports/modules/${module}?format=pdf&download=true`);
});
