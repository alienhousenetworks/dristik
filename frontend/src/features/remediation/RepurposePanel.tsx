import { useState } from 'react';
import { Link } from '@/lib/projectRouting';
import { useMutation } from '@tanstack/react-query';
import { Copy, Repeat2 } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';

type Format = 'linkedin' | 'newsletter' | 'gbp_post' | 'youtube_script' | 'faq_jsonld';
const LABEL: Record<Format, string> = {
  linkedin: 'LinkedIn post', newsletter: 'Newsletter section', gbp_post: 'Business Profile post', youtube_script: 'YouTube outline', faq_jsonld: 'FAQ JSON-LD',
};
interface Asset {
  format: string;
  content?: string;
  subject?: string;
  body?: string;
  cta_url?: string;
  title?: string;
  chapters?: { timestamp: string; topic: string }[];
  schema?: string;
}
interface RepurposeResult { source_item_id: string; source_title: string; source_url: string; assets: Partial<Record<Format, Asset>> }

/** Plain text for an asset, ready to paste into its channel. */
export function assetText(a: Asset): string {
  if (a.chapters) return [a.title, ...a.chapters.map((c) => `${c.timestamp} ${c.topic}`)].filter(Boolean).join('\n');
  if (a.body) return `Subject: ${a.subject ?? ''}\n\n${a.body}`;
  if (a.schema) return a.schema;
  return a.content ?? '';
}

export function RepurposePanel({ itemId }: { itemId: string }) {
  const [formats, setFormats] = useState<Format[]>(['linkedin', 'newsletter', 'gbp_post', 'youtube_script', 'faq_jsonld']);
  const [copied, setCopied] = useState<string | null>(null);
  const mut = useMutation({
    mutationFn: (selected: Format[]) => api.post<RepurposeResult | null>(`/content-studio/items/${itemId}/repurpose`, { formats: selected }),
  });
  const copy = (key: string, text: string) => {
    void navigator.clipboard?.writeText(text).then(() => setCopied(key));
  };
  const toggle = (f: Format) => setFormats((p) => (p.includes(f) ? p.filter((x) => x !== f) : [...p, f]));
  const assets = mut.data?.assets ?? {};

  return (
    <div className="space-y-2 rounded-control border border-line-subtle p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1 text-[12px] font-medium text-ink-primary"><Repeat2 className="h-3.5 w-3.5 text-accent" /> Repurpose for other channels</span>
        {(Object.keys(LABEL) as Format[]).map((f) => (
          <button key={f} type="button" aria-pressed={formats.includes(f)} onClick={() => toggle(f)}
            className={cn('rounded-full border px-2 py-0.5 text-[11px]', formats.includes(f) ? 'border-accent bg-accent/15 text-accent' : 'border-line-subtle text-ink-muted')}>
            {LABEL[f]}
          </button>
        ))}
        <button type="button" disabled={!formats.length || mut.isPending} onClick={() => mut.mutate(formats)}
          className="ml-auto rounded-control bg-accent px-2.5 py-1 text-[12px] font-medium text-white disabled:opacity-50">
          {mut.isPending ? 'Creating…' : 'Create drafts'}
        </button>
      </div>
      <p className="text-[11px] text-ink-muted">Drafts are built from this article&apos;s own text (no new claims are added). Review before posting.</p>
      {mut.error ? <ErrorState error={mut.error} /> : null}
      {(Object.keys(assets) as Format[]).map((f) => {
        const a = assets[f]!;
        const text = assetText(a);
        return (
          <div key={f} className="rounded-control border border-line-subtle bg-canvas p-2">
            <div className="mb-1 flex items-center justify-between text-[12px]">
              <span className="font-medium text-ink-primary">{LABEL[f]}</span>
              <span className="flex items-center gap-2">
                {f === 'gbp_post' ? <Link to="/local/profile-changes" className="text-accent">Send for approval →</Link> : null}
                <button type="button" onClick={() => copy(f, text)} className="inline-flex items-center gap-1 text-ink-muted hover:text-ink-primary" aria-label={`Copy ${LABEL[f]}`}>
                  <Copy className="h-3 w-3" /> {copied === f ? 'Copied' : 'Copy'}
                </button>
              </span>
            </div>
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-ink-secondary">{text}</pre>
            {f === 'gbp_post' ? <div className="text-right text-[10px] text-ink-muted">{text.length}/1500</div> : null}
          </div>
        );
      })}
    </div>
  );
}
