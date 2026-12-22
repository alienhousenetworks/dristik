import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Layers } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { FormattedData } from '@/components/data/DataView';
import { cn } from '@/lib/cn';

type DiagTab = 'manifest' | 'checkpoints' | 'twin' | 'ki-graph' | 'visual_intelligence' | 'run-all/quote' | 'calibration';

const TABS: { id: DiagTab; label: string }[] = [
  { id: 'manifest', label: 'Manifest' },
  { id: 'checkpoints', label: 'Checkpoints' },
  { id: 'twin', label: 'Digital Twin' },
  { id: 'ki-graph', label: 'KI Graph' },
  { id: 'visual_intelligence', label: 'Visual Intel' },
  { id: 'run-all/quote', label: 'Run-All Quote' },
  { id: 'calibration', label: 'Agent Calibration' },
];

export function AuditDiagnosticsPanel({ analysisId }: { analysisId: string }) {
  const [active, setActive] = useState<DiagTab | null>(null);

  const path =
    active === 'calibration'
      ? '/analyses/calibration'
      : active
        ? `/analyses/${encodeURIComponent(analysisId)}/${active}`
        : null;

  const q = useQuery({
    queryKey: ['analyses', 'diagnostics', active, analysisId],
    queryFn: () => api.get<unknown>(path!),
    enabled: Boolean(path),
    retry: false,
  });

  return (
    <section
      className="space-y-3 rounded-card border border-line-subtle bg-surface p-5"
      aria-label="Audit Diagnostics"
    >
      <div>
        <h2 className="flex items-center gap-2 text-[14px] font-semibold text-ink-primary">
          <Layers className="h-4 w-4 text-accent" />
          Audit Diagnostics &amp; Deep-Dives
        </h2>
        <p className="mt-0.5 text-[12px] text-ink-secondary">
          Select a tab to load stored manifest, crawl checkpoints, digital twin, knowledge graph, visual intelligence, run-all quote, or org agent calibration.
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={active === t.id}
            onClick={() => setActive(active === t.id ? null : t.id)}
            className={cn(
              'rounded-control border px-2.5 py-1 text-[12px] transition',
              active === t.id
                ? 'border-accent bg-accent/15 font-medium text-accent'
                : 'border-line-subtle bg-elevated text-ink-secondary hover:text-ink-primary',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {active ? (
        q.isLoading ? (
          <LoadingSkeleton rows={4} />
        ) : q.error ? (
          <ErrorState error={q.error} onRetry={() => void q.refetch()} />
        ) : (
          <FormattedData data={q.data} className="max-h-96 overflow-auto" />
        )
      ) : null}
    </section>
  );
}
