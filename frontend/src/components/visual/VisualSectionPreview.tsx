import { Eye, Sparkles } from 'lucide-react';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { NotMeasured } from '@/components/trust/NotMeasured';

export interface VisualSectionPreviewProps {
  title: string;
  url?: string | null;
  selector?: string | null;
  screenshotUrl?: string | null;
  capturedAt?: string | null;
  currentCopy?: string | null;
  suggestedRewrite?: string | null;
  rewriteReason?: string | null;
}

/**
 * Shared visual evidence preview reused across SEO, GEO, AEO, CRO, Copywriting, and Findings.
 * Never implies that a suggested copywriting rewrite has been published.
 */
export function VisualSectionPreview({
  title,
  url,
  selector,
  screenshotUrl,
  capturedAt,
  currentCopy,
  suggestedRewrite,
  rewriteReason,
}: VisualSectionPreviewProps) {
  return (
    <div className="overflow-hidden rounded-card border border-line-subtle bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated/60 px-4 py-2.5">
        <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-primary">
          <Eye className="h-4 w-4 text-accent" />
          <span>{title}</span>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-ink-muted">
          {selector ? <span>{selector}</span> : null}
          {capturedAt ? <span>· {new Date(capturedAt).toLocaleDateString()}</span> : null}
        </div>
      </div>

      <div className="p-4 space-y-4">
        {screenshotUrl ? (
          <div className="overflow-hidden rounded-[8px] border border-line-subtle bg-canvas">
            <img
              src={screenshotUrl}
              alt={`Captured visual section: ${title}`}
              className="max-h-72 w-full object-contain"
              loading="lazy"
            />
          </div>
        ) : (
          <NotMeasured
            status="DATA_UNAVAILABLE"
            reason="No Playwright section crop captured for this element yet."
          />
        )}

        {currentCopy || suggestedRewrite ? (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div className="rounded-control border border-line-subtle bg-elevated p-3">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
                  Current Copy (Original)
                </span>
                <ProvenanceBadge epistemicClass="PYTHON_VERIFIED" />
              </div>
              <p className="mt-2 text-[13px] text-ink-primary">
                {currentCopy || 'Not extracted'}
              </p>
            </div>
            <div className="rounded-control border border-accent/30 bg-accent-soft/40 p-3">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-accent">
                  <Sparkles className="h-3 w-3" />
                  Suggested Rewrite (Not Published)
                </span>
                <ProvenanceBadge epistemicClass="RECOMMENDATION" />
              </div>
              <p className="mt-2 text-[13px] text-ink-primary">
                {suggestedRewrite || 'No rewrite proposed'}
              </p>
              {rewriteReason ? (
                <p className="mt-2 border-t border-line-subtle pt-1.5 text-[11px] text-ink-secondary">
                  Why: {rewriteReason}
                </p>
              ) : null}
            </div>
          </div>
        ) : null}

        {url ? (
          <div className="truncate font-mono text-[11px] text-ink-muted">Source: {url}</div>
        ) : null}
      </div>
    </div>
  );
}
