import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { DataTableCard, normalizeSeverity } from './SeoSectionLayout';
import type { AuditComparePayload } from './seoTypes';

const FIELD_LABEL: Record<string, string> = {
  status_code: 'HTTP status',
  robots: 'Robots directive',
  canonical: 'Canonical URL',
  title: 'Page title',
  h1: 'Main heading (H1)',
  meta_description: 'Meta description',
  structured_data: 'Structured data',
  word_count: 'Word count',
  ttfb_ms: 'Server response (ms)',
};

/** Page-by-page differences between the baseline audit and this one. */
export function PageChangesCard({ data }: { data: NonNullable<AuditComparePayload['page_changes']> }) {
  return (
    <div>
      <DataTableCard
        title="Page changes since the previous audit"
        count={data.total}
        columns={['Page', 'What changed', 'Previous', 'Current', 'Severity']}
        rows={data.changes.map((c) => [
          <span key="u" className="break-all">{c.url}</span>,
          <span key="f" className="font-medium">{FIELD_LABEL[c.field] ?? c.field}</span>,
          <span key="p" className="break-words">{c.previous ?? '—'}</span>,
          <span key="c" className="break-words">{c.current ?? '—'}</span>,
          <SeverityBadge key="s" severity={normalizeSeverity(c.severity)} />,
        ])}
        emptyTitle="No page changes"
        emptyDescription="Pages crawled by both audits kept the same titles, headings, descriptions, directives and structured data."
      />
      {data.total > data.changes.length ? (
        <p className="mt-1 text-[12px] text-ink-muted">
          Showing the {data.changes.length} most serious of {data.total} changes.
        </p>
      ) : null}
    </div>
  );
}
