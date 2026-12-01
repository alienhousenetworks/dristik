import { useQuery } from '@tanstack/react-query';
import { Gauge } from 'lucide-react';
import { api } from '@/api/client';

interface UsagePayload {
  available: boolean;
  reason?: string;
  audit_tier?: string | null;
  credits_charged?: number | null;
  usage?: {
    audit_depth?: string;
    pack_name?: string | null;
    page_credits_purchased?: number;
    page_credits_used?: number;
    deep_pages_analysed?: number;
    verification_pages_free?: number;
    failed_pages_free?: number;
    pages_with_caps_applied?: number;
    extra_credit_pages?: Array<{ url: string; words: number; credits: number }>;
    timed_out_pages?: string[];
    light_checks_allowed?: number;
    deep_pdfs_allowed?: number;
  };
  url_inventory?: { urls_inventoried?: number; inventory_truncated?: boolean; template_count?: number } | null;
  light_checks?: { urls_scanned?: number; budget?: number } | null;
  link_checks?: { checked?: number; max_checks?: number; broken_internal_count?: number } | null;
  pdf_audit?: { pdfs_found?: number; deep_limit?: number; credits_used?: number; ocr_read?: string[] } | null;
}

const n = (v?: number | null) => (typeof v === 'number' ? v.toLocaleString('en-IN') : '—');

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-control border border-line-subtle bg-elevated px-3 py-2">
      <div className="text-[11px] text-ink-muted">{label}</div>
      <div className="mt-0.5 text-[16px] font-semibold tabular-nums text-ink-primary">{value}</div>
      {hint ? <div className="mt-0.5 text-[11px] text-ink-muted">{hint}</div> : null}
    </div>
  );
}

/** What this audit used: page credits, long pages, free failed pages, and the Deep-only checks. */
export function AuditUsagePanel({ analysisId }: { analysisId: string }) {
  const query = useQuery({
    queryKey: ['analyses', 'usage', analysisId],
    queryFn: () => api.get<UsagePayload>(`/analyses/${analysisId}/usage`),
    retry: false,
  });
  const data = query.data;
  if (query.isLoading || query.error || !data) return null;

  const u = data.usage ?? {};
  const deep = u.audit_depth === 'deep';
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-5">
      <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-primary">
        <Gauge className="h-4 w-4 text-accent" />
        <span>Credit usage</span>
        {u.audit_depth ? (
          <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-medium text-accent">
            {deep ? 'Deep' : 'Light'}
            {u.pack_name ? ` · ${u.pack_name}` : ''}
          </span>
        ) : null}
      </div>
      {!data.available ? (
        <p className="mt-2 text-[12px] text-ink-secondary">{data.reason}</p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat
              label="Page credits used"
              value={`${n(u.page_credits_used)} / ${n(u.page_credits_purchased)}`}
              hint={typeof data.credits_charged === 'number' ? `${n(data.credits_charged)} wallet credits charged` : undefined}
            />
            <Stat label="Pages fully analysed" value={n(u.deep_pages_analysed)} />
            <Stat label="Failed pages (free)" value={n(u.failed_pages_free)} hint="Errors and timeouts are not charged" />
            <Stat label="Extra checks (free)" value={n(u.verification_pages_free)} hint="Pages fetched to confirm template issues" />
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat
              label="URLs inventoried"
              value={n(data.url_inventory?.urls_inventoried)}
              hint={data.url_inventory?.inventory_truncated ? 'Partial: site is larger' : `${n(data.url_inventory?.template_count)} templates`}
            />
            <Stat label="Links status-checked" value={`${n(data.link_checks?.checked)} / ${n(data.link_checks?.max_checks)}`} />
            <Stat
              label="Light checks"
              value={deep ? `${n(data.light_checks?.urls_scanned)} / ${n(u.light_checks_allowed)}` : 'Deep only'}
            />
            <Stat
              label="PDFs audited"
              value={deep ? `${n(data.pdf_audit?.deep_limit ? Math.min(data.pdf_audit.deep_limit, data.pdf_audit.pdfs_found ?? 0) : 0)} / ${n(u.deep_pdfs_allowed)}` : 'Deep only'}
              hint={data.pdf_audit?.ocr_read?.length ? `${data.pdf_audit.ocr_read.length} read with OCR` : undefined}
            />
          </div>
          {u.extra_credit_pages?.length ? (
            <div className="mt-4">
              <div className="text-[12px] font-medium text-ink-secondary">
                Long pages (over 8,000 words use 1 extra credit per 8,000 words, max 3)
              </div>
              <ul className="mt-1.5 space-y-1 text-[12px]">
                {u.extra_credit_pages.slice(0, 10).map((p) => (
                  <li key={p.url} className="flex justify-between gap-3">
                    <span className="truncate font-mono text-ink-primary">{p.url}</span>
                    <span className="shrink-0 tabular-nums text-ink-secondary">
                      {n(p.words)} words · {p.credits} credits
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
