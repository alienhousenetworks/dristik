import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Copy, XCircle } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface WhiteLabelConfig {
  brand_name: string;
  custom_domain: string | null;
  logo_url: string | null;
  primary_color: string;
  footer_text: string | null;
  is_enabled: boolean;
  dns_verification_token: string | null;
  dns_verified_at: string | null;
}
interface VerifyResult {
  verified: boolean;
  domain: string;
  verified_at?: string;
  expected_record?: string;
  observed_records?: string[];
  reason?: string;
}

const KEY = ['tenancy', 'white-label'];

export function WhiteLabelForm() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<WhiteLabelConfig>('/tenancy/white-label') });
  const [form, setForm] = useState({ brand_name: '', custom_domain: '', logo_url: '', primary_color: '#0A66C2', footer_text: '', is_enabled: true });

  useEffect(() => {
    if (q.data) {
      setForm({
        brand_name: q.data.brand_name ?? '', custom_domain: q.data.custom_domain ?? '', logo_url: q.data.logo_url ?? '',
        primary_color: q.data.primary_color ?? '#0A66C2', footer_text: q.data.footer_text ?? '', is_enabled: q.data.is_enabled,
      });
    }
  }, [q.data]);

  const save = useMutation({
    // PUT replaces the whole config, so every field is sent (an earlier form sent two and wiped the rest).
    // The payload is passed as variables, never read from a closure (mutationFn updates after render).
    mutationFn: (body: Record<string, unknown>) => api.put<{ config: WhiteLabelConfig; dns_instructions: string | null }>('/tenancy/white-label', body),
    onSuccess: (data) => qc.setQueryData(KEY, data.config),
  });
  const verify = useMutation({
    mutationFn: () => api.post<VerifyResult>('/tenancy/white-label/verify-dns', {}),
    onSuccess: (r) => { if (r.verified) void qc.invalidateQueries({ queryKey: KEY }); },
  });

  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} />;
  const cfg = q.data!;
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));
  const domainSaved = cfg.custom_domain && cfg.custom_domain === form.custom_domain.trim().toLowerCase();
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({
      brand_name: form.brand_name.trim(), custom_domain: form.custom_domain.trim() || null, logo_url: form.logo_url.trim() || null,
      primary_color: form.primary_color, footer_text: form.footer_text.trim() || null, is_enabled: form.is_enabled,
    });
  };
  const field = 'mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]';

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <form onSubmit={onSubmit} className="space-y-3 rounded-card border border-line-subtle bg-surface p-5">
        <p className="text-[12px] text-ink-secondary">Brand name, logo, accent colour and footer apply to custom reports and emails. Severity and evidence colours are never overridden.</p>
        <label className="block text-[12px] font-medium text-ink-secondary">Brand name<input required value={form.brand_name} onChange={set('brand_name')} className={field} /></label>
        <label className="block text-[12px] font-medium text-ink-secondary">Logo URL (https)<input value={form.logo_url} onChange={set('logo_url')} placeholder="https://…" className={field} /></label>
        <label className="block text-[12px] font-medium text-ink-secondary">Accent colour
          <span className="mt-1 flex items-center gap-2"><input type="color" aria-label="Accent colour" value={form.primary_color} onChange={set('primary_color')} className="h-9 w-12 cursor-pointer rounded border border-line-subtle" /><span className="font-mono text-[12px] text-ink-primary">{form.primary_color}</span></span>
        </label>
        <label className="block text-[12px] font-medium text-ink-secondary">Report footer<input value={form.footer_text} onChange={set('footer_text')} maxLength={240} className={field} /></label>
        <label className="block text-[12px] font-medium text-ink-secondary">Custom report domain<input value={form.custom_domain} onChange={set('custom_domain')} placeholder="reports.youragency.com" className={field} /></label>
        <label className="flex items-center gap-2 text-[12px] text-ink-secondary"><input type="checkbox" checked={form.is_enabled} onChange={set('is_enabled')} /> White-label enabled</label>
        {save.error ? <ErrorState error={save.error} /> : null}
        {save.isSuccess ? <p className="text-[12px] font-medium text-status-ok">Saved.</p> : null}
        <button type="submit" disabled={save.isPending || !form.brand_name.trim()} className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50">
          {save.isPending ? 'Saving…' : 'Save branding'}
        </button>
      </form>

      <div className="space-y-3">
        <div className="rounded-card border border-line-subtle bg-surface p-5 text-[12px]">
          <h3 className="mb-2 text-[13px] font-semibold text-ink-primary">Custom domain ownership</h3>
          {!cfg.custom_domain ? (
            <p className="text-ink-secondary">Save a custom domain to get a DNS verification record.</p>
          ) : (
            <>
              <p className="text-ink-secondary">Add this TXT record at your DNS provider, then verify. DNS changes can take a few minutes to an hour to appear.</p>
              <dl className="mt-2 space-y-1 font-mono text-[11px]">
                <div><dt className="inline text-ink-muted">Type </dt><dd className="inline text-ink-primary">TXT</dd></div>
                <div><dt className="inline text-ink-muted">Name </dt><dd className="inline text-ink-primary">_dristik-verify.{cfg.custom_domain}</dd></div>
                <div className="flex items-center gap-2"><dt className="inline text-ink-muted">Value </dt><dd className="inline break-all text-ink-primary">{cfg.dns_verification_token}</dd>
                  <button type="button" aria-label="Copy TXT value" onClick={() => void navigator.clipboard?.writeText(cfg.dns_verification_token ?? '')}><Copy className="h-3 w-3 text-ink-muted" /></button></div>
              </dl>
              <p className="mt-2">
                {cfg.dns_verified_at
                  ? <span className="inline-flex items-center gap-1 text-status-ok"><CheckCircle2 className="h-3 w-3" /> Verified {cfg.dns_verified_at.slice(0, 10)}</span>
                  : <span className="text-status-degraded">Not verified yet.</span>}
              </p>
              <button type="button" disabled={verify.isPending || !domainSaved} title={domainSaved ? undefined : 'Save the domain first'} onClick={() => verify.mutate()}
                className="mt-2 rounded-control border border-line-subtle px-3 py-1.5 font-medium text-ink-primary hover:bg-elevated disabled:opacity-50">
                {verify.isPending ? 'Checking DNS…' : 'Verify now'}
              </button>
              {verify.error ? <ErrorState error={verify.error} /> : null}
              {verify.data && !verify.data.verified ? (
                <div className="mt-2 text-status-failed">
                  <p className="inline-flex items-center gap-1"><XCircle className="h-3 w-3" /> {verify.data.reason}</p>
                  {verify.data.observed_records?.length ? <p className="text-ink-muted">Found: {verify.data.observed_records.join(', ')}</p> : null}
                </div>
              ) : null}
            </>
          )}
        </div>
        <div className="rounded-card border border-line-subtle p-4" style={{ borderTop: `3px solid ${form.primary_color}` }} aria-label="Report preview">
          <div className="text-[11px] text-ink-muted">{form.brand_name || 'Your brand'}</div>
          {form.logo_url.startsWith('https://') ? <img src={form.logo_url} alt="" className="my-1 h-6" /> : null}
          <div className="text-[15px] font-semibold" style={{ color: form.primary_color }}>Monthly report — example.com</div>
          <div className="mt-3 border-t border-line-subtle pt-1 text-[10px] text-ink-muted">{form.footer_text}</div>
        </div>
      </div>
    </div>
  );
}
