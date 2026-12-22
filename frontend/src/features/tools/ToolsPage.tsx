import { useState, type FormEvent } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState } from '@/components/states/DataStates';
import { FormattedData } from '@/components/data/DataView';

type ToolSlug = 'ai-crawler-checker' | 'llms-txt-validator';

export function ToolsPage() {
  const [url, setUrl] = useState('');
  const [tool, setTool] = useState<ToolSlug>('ai-crawler-checker');

  const runTool = useMutation({
    mutationFn: () => {
      const value = url.trim();
      const body = tool === 'llms-txt-validator' ? { content: value } : { target: value };
      return api.post<Record<string, unknown>>(`/tools/${tool}`, body);
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (url.trim()) runTool.mutate();
  };

  const resultEntries = runTool.data ? Object.entries(runTool.data) : [];

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <PageHeader
        title="Standalone SEO & GEO Tools"
        description="Run targeted checks outside full audit runs (AI crawler access, llms.txt validation)."
      />
      <form
        onSubmit={handleSubmit}
        className="flex flex-wrap items-end gap-3 rounded-card border border-line-subtle bg-surface p-5"
      >
        <div className="min-w-[220px] flex-1">
          <label htmlFor="tool-url" className="block text-[12px] font-medium text-ink-secondary">
            {tool === 'llms-txt-validator' ? 'llms.txt Content' : 'Target URL'}
          </label>
          {tool === 'llms-txt-validator' ? (
            <textarea
              id="tool-url"
              required
              rows={3}
              placeholder="# Site Name&#10;> Concise description"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 font-mono text-[13px]"
            />
          ) : (
            <input
              id="tool-url"
              type="url"
              required
              placeholder="https://example.com"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            />
          )}
        </div>
        <div>
          <label htmlFor="tool-select" className="block text-[12px] font-medium text-ink-secondary">
            Utility
          </label>
          <select
            id="tool-select"
            value={tool}
            onChange={(e) => setTool(e.target.value as ToolSlug)}
            className="mt-1 rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
          >
            <option value="ai-crawler-checker">AI Crawler Access Checker</option>
            <option value="llms-txt-validator">llms.txt Validator</option>
          </select>
        </div>
        <button
          type="submit"
          disabled={runTool.isPending}
          className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          {runTool.isPending ? 'Running…' : 'Run Check'}
        </button>
      </form>

      {runTool.error ? <ErrorState error={runTool.error} /> : null}
      {resultEntries.length > 0 ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {resultEntries
              .filter(([, v]) => v === null || typeof v !== 'object')
              .map(([k, v]) => (
                <div key={k} className="rounded-card border border-line-subtle bg-surface p-3.5">
                  <div className="font-mono text-[11px] uppercase text-ink-muted">{k}</div>
                  <div className="mt-1 font-mono text-[13px] font-medium text-ink-primary">
                    {v === null || v === undefined ? '—' : String(v)}
                  </div>
                </div>
              ))}
          </div>
          <details open className="rounded-card border border-line-subtle bg-surface p-4">
            <summary className="cursor-pointer font-mono text-[12px] font-medium text-ink-secondary">
              Detailed Tool Output
            </summary>
            <FormattedData data={runTool.data} className="mt-2" />
          </details>
        </div>
      ) : null}
      <ScopedToolsPanel
        title="More Diagnostic & Content Tools"
        description="Run AI crawler checker, AI visibility gap, grounded content draft, and weekly check-in tools."
        prefixes={['/tools/']}
      />
    </div>
  );
}
