import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { useNavigate } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { useActiveProject } from '@/stores/projectStore';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState } from '@/components/states/DataStates';

export function QuickScanPage() {
  const { project } = useActiveProject();
  const [url, setUrl] = useState(project ? `https://${project.primary_domain}` : '');
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const launchMutation = useMutation({
    mutationFn: () =>
      api.post<{ analysis_id: string }>('/analyses', {
        website_url: url.trim(),
        target_pillars: ['seo', 'geo', 'aeo', 'cro'],
        crawl_profile: 'quick',
        max_crawl_pages: 5,
        audit_tier: 'basic',
        ...(project ? { project_id: project.project_id } : {}),
      }),
    onSuccess: (res) => {
      // The new audit is in every list and may have used credits.
      for (const key of ['analyses', 'payments', 'billing']) void queryClient.invalidateQueries({ queryKey: [key] });
      navigate(`/execution/${res.analysis_id}`);
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (url.trim()) launchMutation.mutate();
  };

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <PageHeader
        title="Quick Scan"
        description="Constrained sample audit (5-page cap, deterministic basic tier) for fast initial triage."
      />
      <div className="flex items-start gap-2.5 rounded-card border border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] p-4 text-[13px] text-[var(--sev-high)]">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          Limited sample — not a comprehensive audit. Uses <code className="font-mono">crawl_profile=quick</code> and{' '}
          <code className="font-mono">max_crawl_pages=5</code>.
        </span>
      </div>
      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-card border border-line-subtle bg-surface p-6"
      >
        <div>
          <label htmlFor="quick-url" className="block text-[12px] font-medium text-ink-secondary">
            Target website URL
          </label>
          <input
            id="quick-url"
            type="url"
            required
            placeholder="https://example.com"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
          />
        </div>
        {launchMutation.error ? <ErrorState error={launchMutation.error} /> : null}
        <button
          type="submit"
          disabled={launchMutation.isPending}
          className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          {launchMutation.isPending ? 'Starting Quick Scan…' : 'Start Quick Scan'}
        </button>
      </form>
    </div>
  );
}
