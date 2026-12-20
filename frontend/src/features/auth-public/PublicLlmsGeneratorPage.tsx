import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Check, Copy, Download, FileCode2 } from 'lucide-react';
import { api } from '@/api/client';

interface PublicLlmsResult {
  domain: string;
  pages_scanned: number;
  included: number;
  excluded: number;
  llms_txt: string;
  validation: { valid: boolean; issues: { severity: string; message: string }[]; links: number; bytes?: number };
  rows: { url: string; title: string; section: string; included: boolean; score: { total: number }; reason_text: string[] }[];
}

export function PublicLlmsGeneratorPage() {
  const [domain, setDomain] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PublicLlmsResult | null>(null);
  const [copied, setCopied] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!domain.trim()) return;
    setLoading(true);
    setError(null);
    setCopied(false);
    try {
      const res = await api.post<PublicLlmsResult>('/public/llms-txt', { domain: domain.trim(), max_pages: 12 });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate llms.txt');
    } finally {
      setLoading(false);
    }
  }

  function copyText() {
    if (!result) return;
    void navigator.clipboard.writeText(result.llms_txt);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  function downloadFile() {
    if (!result) return;
    const blob = new Blob([result.llms_txt], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'llms.txt';
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="min-h-screen bg-canvas px-4 py-10 text-ink-primary">
      <div className="mx-auto max-w-4xl space-y-6">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-[14px] font-semibold">
            <FileCode2 className="h-5 w-5 text-accent" />
            <span>Dristik · Free llms.txt Generator</span>
          </div>
          <div className="flex items-center gap-3 text-[12px]">
            <Link to="/grader" className="text-ink-secondary hover:text-ink-primary">AI Grader</Link>
            <Link to="/login" className="text-ink-secondary hover:text-ink-primary">Sign in</Link>
            <Link to="/signup" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white">Start workspace</Link>
          </div>
        </div>

        <div className="rounded-card border border-line-subtle bg-surface p-6">
          <h1 className="text-[22px] font-semibold">Generate an llmstxt.org-compliant llms.txt</h1>
          <p className="mt-1 text-[13px] text-ink-secondary">
            Scans your live homepage, robots.txt, sitemap.xml, and top internal pages. Nothing is invented — titles and descriptions come directly from your site.
          </p>
          <form onSubmit={onSubmit} className="mt-4 flex flex-wrap gap-2">
            <input
              type="text"
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              placeholder="example.com"
              aria-label="Website domain"
              className="flex-1 rounded-control border border-line-default bg-canvas px-3 py-2 text-[13px]"
            />
            <button
              type="submit"
              disabled={loading || !domain.trim()}
              className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white disabled:opacity-50"
            >
              {loading ? 'Scanning…' : 'Generate llms.txt'}
            </button>
          </form>
          {error && <p className="mt-3 text-[12px] text-red-600">{error}</p>}
        </div>

        {result && (
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-4">
              <div className="rounded-card border border-line-subtle bg-surface p-3">
                <div className="text-[11px] text-ink-muted">Domain</div>
                <div className="text-[14px] font-semibold">{result.domain}</div>
              </div>
              <div className="rounded-card border border-line-subtle bg-surface p-3">
                <div className="text-[11px] text-ink-muted">Pages scanned</div>
                <div className="text-[14px] font-semibold">{result.pages_scanned}</div>
              </div>
              <div className="rounded-card border border-line-subtle bg-surface p-3">
                <div className="text-[11px] text-ink-muted">Links included</div>
                <div className="text-[14px] font-semibold">{result.included}</div>
              </div>
              <div className="rounded-card border border-line-subtle bg-surface p-3">
                <div className="text-[11px] text-ink-muted">Validation</div>
                <div className="text-[14px] font-semibold">{result.validation.valid ? 'Valid' : 'Needs review'}</div>
              </div>
            </div>

            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="mb-2 flex items-center justify-between">
                <h2 className="text-[14px] font-semibold">Generated llms.txt</h2>
                <div className="flex gap-2">
                  <button type="button" onClick={copyText} className="inline-flex items-center gap-1 rounded-control border border-line-default px-2.5 py-1 text-[12px]">
                    {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    {copied ? 'Copied' : 'Copy'}
                  </button>
                  <button type="button" onClick={downloadFile} className="inline-flex items-center gap-1 rounded-control bg-accent px-2.5 py-1 text-[12px] text-white">
                    <Download className="h-3.5 w-3.5" /> Download
                  </button>
                </div>
              </div>
              <pre className="max-h-96 overflow-auto rounded-control bg-elevated p-3 font-mono text-[12px] whitespace-pre-wrap">{result.llms_txt}</pre>
              {result.validation.issues.length > 0 && (
                <ul className="mt-3 space-y-1 text-[12px] text-ink-secondary">
                  {result.validation.issues.map((i, idx) => (
                    <li key={idx}>[{i.severity}] {i.message}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <h2 className="mb-2 text-[14px] font-semibold">Page selection ({result.rows.length})</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[12px]">
                  <thead>
                    <tr className="border-b border-line-subtle text-ink-secondary">
                      <th className="py-1.5 pr-3">Page</th>
                      <th className="py-1.5 pr-3">Section</th>
                      <th className="py-1.5 pr-3">Score</th>
                      <th className="py-1.5">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.rows.map((r) => (
                      <tr key={r.url} className="border-t border-line-subtle">
                        <td className="py-1.5 pr-3 font-mono text-[11px]">{r.url}</td>
                        <td className="py-1.5 pr-3">{r.section}</td>
                        <td className="py-1.5 pr-3">{r.score.total}</td>
                        <td className="py-1.5">{r.included ? 'Included' : r.reason_text.join('; ') || 'Excluded'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
