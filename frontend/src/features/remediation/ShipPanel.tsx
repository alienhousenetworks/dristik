import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Check, Copy, Download } from 'lucide-react';
import { api, API_BASE, ApiError } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Hand the fixes to developers (patch pack: zip, single files, Markdown for Notion/Jira)
 * and, once they are live, ask search engines to re-crawl the changed URLs (IndexNow).
 */

interface PackFiles {
  domain: string;
  files: Record<string, string>;
  file_names: string[];
}
interface IndexNowResult {
  status: string;
  submitted_count?: number;
  accepted?: boolean;
  error?: string;
  urls?: string[];
  providers?: Record<string, unknown>;
}

const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const btn = 'inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
const btnQuiet = 'inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50';

async function downloadZip(auditId: string) {
  const res = await fetch(`${API_BASE}/analyses/${encodeURIComponent(auditId)}/patch-pack/zip`, { credentials: 'include' });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = (await res.json()) as { detail?: string };
      detail = String(j.detail ?? detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError({ status: res.status, endpoint: res.url, detail, requestId: res.headers.get('x-request-id') });
  }
  const blob = await res.blob();
  const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') ?? '')?.[1] ?? 'patch_pack.zip';
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="inline-flex items-center gap-1 text-[12px] text-accent hover:underline"
      onClick={() => {
        void navigator.clipboard?.writeText(text);
        setDone(true);
      }}
    >
      {done ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      {done ? 'Copied' : 'Copy'}
    </button>
  );
}

export function ShipPanel({ auditId, domain, deployedUrls }: { auditId: string | null; domain: string | null; deployedUrls: string[] }) {
  if (!auditId) return <p className="text-[13px] text-ink-secondary">Pick an audit above to get its developer pack.</p>;
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <PatchPack auditId={auditId} />
      <IndexNow domain={domain} deployedUrls={deployedUrls} />
    </div>
  );
}

function PatchPack({ auditId }: { auditId: string }) {
  const files = useQuery({
    queryKey: ['patch-pack', 'files', auditId],
    queryFn: () => api.get<PackFiles>(`/analyses/${auditId}/patch-pack/files`),
    retry: false,
  });
  const [open, setOpen] = useState<string>('');
  const zip = useMutation({ mutationFn: () => downloadZip(auditId) });
  const notion = useMutation({
    mutationFn: () => api.get<{ notion_markdown: string }>(`/analyses/${auditId}/patch-pack/notion`),
  });
  const names = files.data?.file_names ?? [];
  const current = open || names[0] || '';
  const tierLocked = zip.error instanceof ApiError && zip.error.status === 403;

  return (
    <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-5" aria-label="Developer pack">
      <div>
        <h2 className="text-[14px] font-semibold text-ink-primary">Developer pack</h2>
        <p className="text-[12px] text-ink-secondary">Every fix from this audit as files a developer can drop in: structured data, meta tags, FAQ markup, llms.txt, robots.txt.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={btn} disabled={zip.isPending} onClick={() => zip.mutate()}>
          <Download className="h-4 w-4" />
          {zip.isPending ? 'Preparing…' : 'Download zip'}
        </button>
        <button type="button" className={btnQuiet} disabled={notion.isPending} onClick={() => notion.mutate()}>
          {notion.isPending ? 'Building…' : 'Markdown for Notion or Jira'}
        </button>
      </div>
      {tierLocked ? (
        <p className="text-[13px] text-status-degraded">The zip download is not included in this audit's plan. You can still copy each file below.</p>
      ) : zip.error ? (
        <ErrorState error={zip.error} />
      ) : null}
      {notion.error ? <ErrorState error={notion.error} /> : null}
      {notion.data ? (
        <div className="rounded-control border border-line-subtle bg-canvas">
          <div className="flex justify-end border-b border-line-subtle px-3 py-1.5">
            <CopyButton text={notion.data.notion_markdown} />
          </div>
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap p-3 font-mono text-[12px] text-ink-primary">{notion.data.notion_markdown}</pre>
        </div>
      ) : null}

      {files.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {files.error ? <ErrorState error={files.error} /> : null}
      {names.length ? (
        <div className="rounded-control border border-line-subtle">
          <div className="flex flex-wrap items-center gap-1 border-b border-line-subtle p-1.5" role="tablist" aria-label="Pack files">
            {names.map((n) => (
              <button
                key={n}
                type="button"
                role="tab"
                aria-selected={n === current}
                onClick={() => setOpen(n)}
                className={`rounded-control px-2 py-1 font-mono text-[12px] ${n === current ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated'}`}
              >
                {n}
              </button>
            ))}
            <span className="ml-auto pr-1.5">
              <CopyButton key={current} text={files.data?.files[current] ?? ''} />
            </span>
          </div>
          <pre className="max-h-80 overflow-auto whitespace-pre-wrap p-3 font-mono text-[12px] text-ink-primary">{files.data?.files[current] ?? ''}</pre>
        </div>
      ) : files.data ? (
        <p className="text-[13px] text-ink-secondary">This audit produced no pack files.</p>
      ) : null}
    </section>
  );
}

function IndexNow({ domain, deployedUrls }: { domain: string | null; deployedUrls: string[] }) {
  const host = useMemo(() => (domain ?? '').replace(/^https?:\/\//, '').split('/')[0], [domain]);
  const [text, setText] = useState(() => deployedUrls.join('\n'));
  const urls = text
    .split(/\s+/)
    .map((u) => u.trim())
    .filter(Boolean);
  const submit = useMutation({
    mutationFn: () => api.post<IndexNowResult>('/seo/indexnow/submit', { host, urls }),
  });
  const r = submit.data;
  const ok = r?.accepted;

  return (
    <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-5" aria-label="Ask search engines to re-crawl">
      <div>
        <h2 className="text-[14px] font-semibold text-ink-primary">Ask search engines to re-crawl</h2>
        <p className="text-[12px] text-ink-secondary">
          After fixes are live, send the changed pages to IndexNow (Bing, Yandex, Seznam and others). Google does not use IndexNow.
        </p>
      </div>
      {!host ? <p className="text-[13px] text-ink-secondary">Pick an audit to know which site to submit for.</p> : null}
      <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
        Pages on {host || 'the site'}, one per line{deployedUrls.length ? ' (prefilled with pages from deployed patches)' : ''}
        <textarea className={`${input} h-32 font-mono`} value={text} onChange={(e) => setText(e.target.value)} placeholder={`https://${host || 'example.com'}/page`} />
      </label>
      <div className="flex items-center gap-2">
        <button type="button" className={btn} disabled={!host || urls.length === 0 || submit.isPending} onClick={() => submit.mutate()}>
          {submit.isPending ? 'Submitting…' : `Submit ${urls.length} page${urls.length === 1 ? '' : 's'}`}
        </button>
      </div>
      {submit.error ? <ErrorState error={submit.error} /> : null}
      {r ? (
        <div className="rounded-control border border-line-subtle bg-canvas p-3 text-[13px]">
          <p className={ok ? 'text-status-ok' : 'text-status-failed'}>
            {ok ? `Accepted: ${r.submitted_count ?? urls.length} pages sent.` : r.status === 'KEY_NOT_CONFIGURED' ? 'IndexNow is not set up on this server yet.' : `Not accepted (${r.status.replace(/_/g, ' ').toLowerCase()}).`}
          </p>
          {r.error ? <p className="mt-1 text-[12px] text-ink-muted">{r.error}</p> : null}
          {r.status === 'KEY_NOT_CONFIGURED' ? (
            <p className="mt-1 text-[12px] text-ink-muted">An admin needs to generate an IndexNow key under Integrations and publish the key file on the site.</p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
