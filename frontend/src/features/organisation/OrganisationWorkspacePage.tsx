import { useState, type FormEvent } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';

type OrgTab = 'overview' | 'white-label' | 'sso';

interface OrgPayload {
  id?: string;
  name?: string;
  role?: string;
  members?: Array<{ id?: string; email?: string; full_name?: string; role?: string }>;
}

export function OrganisationWorkspacePage({ initialTab = 'overview' }: { initialTab?: OrgTab }) {
  const [tab, setTab] = useState<OrgTab>(initialTab);
  const [brandName, setBrandName] = useState('');
  const [accentHex, setAccentHex] = useState('#0A66C2');

  const orgQuery = useQuery({
    queryKey: ['orgs', 'me'],
    queryFn: () => api.get<OrgPayload>('/orgs/me'),
    retry: false,
  });

  const whiteLabelMutation = useMutation({
    mutationFn: () =>
      api.put('/tenancy/white-label', {
        brand_name: brandName.trim() || orgQuery.data?.name || 'Dristik',
        primary_color: accentHex,
      }),
  });

  const handleSaveBrand = (e: FormEvent) => {
    e.preventDefault();
    whiteLabelMutation.mutate();
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Organisation & Governance"
        description="Organisation identity, role visibility, white-label branding, and enterprise SSO/SCIM status."
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['overview', 'Overview & Members'],
            ['white-label', 'White-Label Branding'],
            ['sso', 'SSO / SCIM Status'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'sso' ? (
        <NotMeasured
          status="NOT_CONFIGURED"
          reason="Not enabled on this deployment — SAML SSO and SCIM routes are intentionally unmounted on the backend."
        />
      ) : tab === 'white-label' ? (
        <form
          onSubmit={handleSaveBrand}
          className="max-w-lg space-y-4 rounded-card border border-line-subtle bg-surface p-6"
        >
          <p className="text-[12px] text-ink-secondary">
            White-label customises brand name, logo, and primary accent only. Semantic severity and provenance colours can never be overridden.
          </p>
          <div>
            <label htmlFor="wl-name" className="block text-[12px] font-medium text-ink-secondary">
              Brand Name
            </label>
            <input
              id="wl-name"
              value={brandName}
              onChange={(e) => setBrandName(e.target.value)}
              placeholder="Your Agency or Enterprise Name"
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            />
          </div>
          <div>
            <label htmlFor="wl-accent" className="block text-[12px] font-medium text-ink-secondary">
              Primary Accent Colour
            </label>
            <div className="mt-1 flex items-center gap-2">
              <input
                id="wl-accent"
                type="color"
                value={accentHex}
                onChange={(e) => setAccentHex(e.target.value)}
                className="h-9 w-12 cursor-pointer rounded border border-line-subtle"
              />
              <span className="font-mono text-[12px] text-ink-primary">{accentHex}</span>
            </div>
          </div>
          {whiteLabelMutation.error ? <ErrorState error={whiteLabelMutation.error} /> : null}
          {whiteLabelMutation.isSuccess ? (
            <div className="text-[12px] font-medium text-[var(--status-ok)]">
              White-label configuration saved.
            </div>
          ) : null}
          <button
            type="submit"
            disabled={whiteLabelMutation.isPending}
            className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {whiteLabelMutation.isPending ? 'Saving…' : 'Save Branding'}
          </button>
        </form>
      ) : orgQuery.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : orgQuery.error ? (
        <ErrorState error={orgQuery.error} onRetry={() => void orgQuery.refetch()} />
      ) : (
        <div className="rounded-card border border-line-subtle bg-surface p-5">
          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-3 text-[13px]">
            <div>
              <dt className="text-[11px] text-ink-muted">Organisation</dt>
              <dd className="mt-0.5 font-semibold text-ink-primary">{orgQuery.data?.name ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-muted">Your Role</dt>
              <dd className="mt-0.5 font-mono text-ink-primary">{orgQuery.data?.role ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-muted">Members</dt>
              <dd className="mt-0.5 tabular-nums font-mono text-ink-primary">
                {orgQuery.data?.members?.length ?? '—'}
              </dd>
            </div>
          </dl>
        </div>
      )}
    </div>
  );
}
