import { Info } from 'lucide-react';
import { useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';

const CLIENT_PRESETS = [
  {
    id: 'quick',
    name: 'Quick Scan',
    summary: '5-page sample crawl, deterministic basic tier, all 4 pillars.',
    preset: { target_pillars: ['seo', 'geo', 'aeo', 'cro'], crawl_profile: 'quick', max_crawl_pages: 5, audit_tier: 'basic' },
  },
  {
    id: 'comprehensive',
    name: 'Comprehensive Deep Audit',
    summary: 'Deep crawl (50 pages), enterprise tier, all 4 pillars.',
    preset: { target_pillars: ['seo', 'geo', 'aeo', 'cro'], crawl_profile: 'deep', max_crawl_pages: 50, audit_tier: 'enterprise' },
  },
  {
    id: 'combined',
    name: 'Combined 4-Pillar',
    summary: 'Standard crawl (20 pages) across SEO, GEO, AEO, and CRO.',
    preset: { target_pillars: ['seo', 'geo', 'aeo', 'cro'], crawl_profile: 'standard', max_crawl_pages: 20, audit_tier: 'pro' },
  },
  {
    id: 'competitor',
    name: 'Competitor Benchmark',
    summary: 'Standard crawl pre-configured to add rival domains in Step 3.',
    preset: { target_pillars: ['seo', 'geo', 'aeo', 'cro'], crawl_profile: 'standard', max_crawl_pages: 20, audit_tier: 'pro' },
  },
] as const;

export function AuditPresetsPage() {
  const navigate = useNavigate();

  return (
    <div className="space-y-5">
      <PageHeader
        title="Audit Presets"
        description="Reusable client-side audit configurations for faster wizard setup."
      />
      <div
        role="status"
        className="flex items-center gap-2 rounded-card border border-line-subtle bg-elevated px-4 py-3 text-[13px] text-ink-secondary"
      >
        <Info className="h-4 w-4 shrink-0 text-accent" />
        <span>Templates are client-side presets and are not stored by the backend.</span>
      </div>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {CLIENT_PRESETS.map((item) => (
          <div
            key={item.id}
            className="flex flex-col justify-between rounded-card border border-line-subtle bg-surface p-5"
          >
            <div>
              <h2 className="text-[15px] font-semibold text-ink-primary">{item.name}</h2>
              <p className="mt-1 text-[13px] text-ink-secondary">{item.summary}</p>
              <pre className="mt-3 overflow-x-auto rounded-control bg-elevated p-2.5 font-mono text-[11px] text-ink-secondary">
                {JSON.stringify(item.preset, null, 2)}
              </pre>
            </div>
            <button
              type="button"
              onClick={() => navigate('/audits/new', { state: { preset: item.preset } })}
              className="mt-4 self-start rounded-control bg-accent px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
            >
              Apply in Wizard
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
