import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState } from '@/components/states/DataStates';

export function ToolsPage() {
  const [url, setUrl] = useState('');
  const [tool, setTool] = useState<'ai-crawler-check' | 'llms-txt'>('ai-crawler-check');

  const runTool = useMutation({
    mutationFn: () =>
      api.post<Record<string, unknown>>(`/tools/${tool}`, { website_url: url.trim(), url: url.trim() }),
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (url.trim()) runTool.mutate();
  };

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
            Target URL
          </label>
          <input
            id="tool-url"
            type="url"
            required
            placeholder="https://example.com"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
          />
        </div>
        <div>
          <label htmlFor="tool-select" className="block text-[12px] font-medium text-ink-secondary">
            Utility
          </label>
          <select
            id="tool-select"
            value={tool}
            onChange={(e) => setTool(e.target.value as 'ai-crawler-check' | 'llms-txt')}
            className="mt-1 rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
          >
            <option value="ai-crawler-check">AI Crawler Access Checker</option>
            <option value="llms-txt">llms.txt Validator</option>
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
      {runTool.data ? (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(runTool.data, null, 2)}
        </pre>
      ) : null}
    </div>
  );
}
