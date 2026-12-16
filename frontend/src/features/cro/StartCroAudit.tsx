import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { useNavigate } from '@/lib/projectRouting';
import { ErrorState } from '@/components/states/DataStates';

/** Start a conversion audit of one page or site. It runs in the background and opens when started. */
export function StartCroAudit({ defaultUrl }: { defaultUrl?: string }) {
  const navigate = useNavigate();
  const [url, setUrl] = useState(defaultUrl ?? '');
  const [mode, setMode] = useState('standard');
  const start = useMutation({
    mutationFn: () =>
      api.post<{ audit: { audit_id: string } }>('/cro/audits', { target_url: url.trim(), mode, run_async: true }, undefined),
    onSuccess: (r) => navigate(`/cro/audits/${encodeURIComponent(r.audit.audit_id)}`),
  });
  return (
    <form
      className="flex flex-wrap items-center gap-2 rounded-card border border-line-subtle bg-surface p-3 text-[13px]"
      aria-label="Start a conversion audit"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        start.mutate();
      }}
    >
      <span className="font-medium text-ink-primary">Start a conversion audit</span>
      <input className="min-w-[220px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Page or site" type="url" placeholder="https://example.com/pricing" required value={url} onChange={(e) => setUrl(e.target.value)} />
      <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Depth" value={mode} onChange={(e) => setMode(e.target.value)}>
        <option value="quick">Quick</option>
        <option value="standard">Standard</option>
        <option value="deep">Deep</option>
      </select>
      <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={start.isPending}>{start.isPending ? 'Starting…' : 'Start'}</button>
      {start.error ? <div className="w-full"><ErrorState error={start.error} /></div> : null}
    </form>
  );
}
