import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState } from '@/components/states/DataStates';

type PillarKey = 'seo' | 'geo' | 'aeo' | 'cro';

interface WizardPresetState {
  target_pillars?: PillarKey[];
  crawl_profile?: string;
  max_crawl_pages?: number;
  audit_tier?: string;
}

const STEPS = [
  '1. Target',
  '2. Scope',
  '3. Competitors',
  '4. Crawl',
  '5. Tier & Quote',
  '6. Review JSON',
] as const;

const PAGE_PRESETS = [1, 5, 10, 25, 50, 100] as const;

export function NewAuditWizardPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const preset = (location.state as { preset?: WizardPresetState } | null)?.preset;

  const [step, setStep] = useState(0);
  const [websiteUrl, setWebsiteUrl] = useState('');
  const [country, setCountry] = useState('Global');
  const [language, setLanguage] = useState('en');
  const [industry, setIndustry] = useState('');
  const [siteType, setSiteType] = useState('');
  const [notes, setNotes] = useState('');
  const [pillars, setPillars] = useState<PillarKey[]>(
    preset?.target_pillars ?? ['seo', 'geo', 'aeo', 'cro'],
  );
  const [competitorInput, setCompetitorInput] = useState('');
  const [competitors, setCompetitors] = useState<string[]>([]);
  const [crawlProfile, setCrawlProfile] = useState<'standard' | 'deep' | 'full_site'>(
    preset?.crawl_profile === 'deep' || preset?.crawl_profile === 'full_site'
      ? preset.crawl_profile
      : 'standard',
  );
  const [maxPages, setMaxPages] = useState(preset?.max_crawl_pages ?? 10);
  const [crawlDepth, setCrawlDepth] = useState(5);
  const [jsRenderMode, setJsRenderMode] = useState<'auto' | 'always' | 'off'>('auto');
  const [auditTier, setAuditTier] = useState(preset?.audit_tier ?? 'basic');
  const [voucherCode, setVoucherCode] = useState('');

  const isFullSite = crawlProfile === 'full_site';

  const balanceQuery = useQuery({
    queryKey: ['payments', 'credits', 'balance'],
    queryFn: () => api.get<{ credits?: number; balance?: number }>('/payments/credits/balance'),
    retry: false,
  });

  const quoteQuery = useQuery({
    queryKey: ['payments', 'quote', auditTier, crawlProfile, isFullSite ? null : maxPages],
    queryFn: () =>
      api.get<{ credits_required?: number; amount?: number; currency?: string; detail?: string }>(
        '/payments/quote',
        {
          tier: auditTier,
          crawl_profile: crawlProfile,
          ...(isFullSite ? {} : { max_pages: maxPages }),
        },
      ),
    enabled: step >= 4,
    retry: false,
  });

  const payload = {
    website_url: websiteUrl.trim(),
    target_pillars: pillars,
    competitors,
    crawl_profile: crawlProfile,
    max_crawl_pages: isFullSite ? null : maxPages,
    crawl_depth: crawlDepth,
    js_render_mode: jsRenderMode,
    audit_tier: auditTier,
    country,
    language,
    ...(industry.trim() ? { industry: industry.trim() } : {}),
    ...(siteType.trim() ? { site_type: siteType.trim() } : {}),
    ...(notes.trim() ? { declared_site_type_notes: notes.trim() } : {}),
    ...(voucherCode.trim() ? { voucher_code: voucherCode.trim() } : {}),
  };

  const submitMutation = useMutation({
    mutationFn: () => api.post<{ analysis_id: string }>('/analyses', payload),
    onSuccess: (res) => {
      navigate(`/execution/${res.analysis_id}`);
    },
  });

  const { reset: resetSubmit } = submitMutation;
  useEffect(() => {
    if (step === 5) resetSubmit();
  }, [step, resetSubmit]);

  const togglePillar = (key: PillarKey) => {
    setPillars((prev) =>
      prev.includes(key) ? (prev.length > 1 ? prev.filter((p) => p !== key) : prev) : [...prev, key],
    );
  };

  const addCompetitor = () => {
    const cleaned = competitorInput.trim();
    if (!cleaned || competitors.includes(cleaned)) return;
    setCompetitors((prev) => [...prev, cleaned]);
    setCompetitorInput('');
  };

  const canAdvance = step === 0 ? websiteUrl.trim().length > 3 : true;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader
        title="New Audit Wizard"
        description="Configure target, pillars, competitors, crawl limits, and verify exact request payload before launch."
      />

      <ol className="grid grid-cols-2 gap-2 sm:grid-cols-6">
        {STEPS.map((label, idx) => (
          <li key={label}>
            <button
              type="button"
              onClick={() => (idx <= step || canAdvance ? setStep(idx) : undefined)}
              className={`w-full rounded-control border px-2.5 py-2 text-left text-[12px] font-medium transition-colors duration-micro ${
                idx === step
                  ? 'border-accent bg-accent-soft text-accent'
                  : idx < step
                    ? 'border-line-subtle bg-surface text-ink-primary'
                    : 'border-line-subtle bg-elevated text-ink-muted'
              }`}
            >
              {label}
            </button>
          </li>
        ))}
      </ol>

      <div className="rounded-card border border-line-subtle bg-surface p-6">
        {step === 0 ? (
          <div className="space-y-4">
            <div>
              <label htmlFor="wiz-url" className="block text-[12px] font-medium text-ink-secondary">
                Target Website URL *
              </label>
              <input
                id="wiz-url"
                type="url"
                required
                placeholder="https://example.com"
                value={websiteUrl}
                onChange={(e) => setWebsiteUrl(e.target.value)}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px] text-ink-primary"
              />
            </div>

            {/* Crawl Scope & Page Count Selector right on Step 1 */}
            <div className="rounded-control border border-line-subtle bg-elevated/60 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-[13px] font-semibold text-ink-primary">
                    Pages to Crawl
                  </div>
                  <div className="text-[11px] text-ink-secondary">
                    Choose a specific page limit or enable Full Site Crawl (respects backend safety ceiling).
                  </div>
                </div>
                <div className="inline-flex rounded-control border border-line-subtle bg-surface p-0.5 text-[12px]">
                  <button
                    type="button"
                    onClick={() => setCrawlProfile(crawlProfile === 'full_site' ? 'standard' : crawlProfile)}
                    className={`rounded-[6px] px-3 py-1 font-medium transition-colors duration-micro ${
                      !isFullSite ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary'
                    }`}
                  >
                    Specific Pages
                  </button>
                  <button
                    type="button"
                    onClick={() => setCrawlProfile('full_site')}
                    className={`rounded-[6px] px-3 py-1 font-medium transition-colors duration-micro ${
                      isFullSite ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary'
                    }`}
                  >
                    Full Site Crawl
                  </button>
                </div>
              </div>

              {isFullSite ? (
                <div className="rounded-control border border-accent/30 bg-accent-soft/50 px-3 py-2 text-[12px] text-ink-primary">
                  <span className="font-semibold text-accent">Full Site Crawl enabled</span> — sends{' '}
                  <code className="font-mono">crawl_profile: "full_site"</code> and{' '}
                  <code className="font-mono">max_crawl_pages: null</code> so Dristik crawls all discoverable site URLs up to the server safety ceiling.
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  {PAGE_PRESETS.map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => setMaxPages(n)}
                      className={`rounded-control border px-3 py-1.5 font-mono text-[12px] transition-colors duration-micro ${
                        maxPages === n
                          ? 'border-accent bg-accent-soft font-semibold text-accent'
                          : 'border-line-subtle bg-surface text-ink-secondary hover:border-line-strong'
                      }`}
                    >
                      {n} {n === 1 ? 'page' : 'pages'}
                    </button>
                  ))}
                  <div className="flex items-center gap-1.5 pl-1">
                    <label htmlFor="wiz-pages-step1" className="text-[12px] text-ink-muted">
                      Custom:
                    </label>
                    <input
                      id="wiz-pages-step1"
                      type="number"
                      min={1}
                      max={500}
                      value={maxPages}
                      onChange={(e) => setMaxPages(Math.max(1, Math.min(500, Number(e.target.value) || 1)))}
                      className="w-20 rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[13px] text-ink-primary"
                    />
                  </div>
                </div>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="wiz-country" className="block text-[12px] font-medium text-ink-secondary">
                  Country
                </label>
                <input
                  id="wiz-country"
                  value={country}
                  onChange={(e) => setCountry(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                />
              </div>
              <div>
                <label htmlFor="wiz-lang" className="block text-[12px] font-medium text-ink-secondary">
                  Language
                </label>
                <input
                  id="wiz-lang"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                />
              </div>
              <div>
                <label htmlFor="wiz-industry" className="block text-[12px] font-medium text-ink-secondary">
                  Industry (optional)
                </label>
                <input
                  id="wiz-industry"
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                />
              </div>
              <div>
                <label htmlFor="wiz-sitetype" className="block text-[12px] font-medium text-ink-secondary">
                  Site type (optional)
                </label>
                <input
                  id="wiz-sitetype"
                  value={siteType}
                  onChange={(e) => setSiteType(e.target.value)}
                  placeholder="SaaS, Ecommerce, B2B..."
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                />
              </div>
            </div>
            <div>
              <label htmlFor="wiz-notes" className="block text-[12px] font-medium text-ink-secondary">
                Context notes (optional)
              </label>
              <textarea
                id="wiz-notes"
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]"
              />
            </div>
          </div>
        ) : null}

        {step === 1 ? (
          <div className="space-y-3">
            <p className="text-[13px] text-ink-secondary">
              Select the independent audit pillars to execute. Scores remain separate and are never averaged.
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {(['seo', 'geo', 'aeo', 'cro'] as const).map((key) => {
                const checked = pillars.includes(key);
                return (
                  <label
                    key={key}
                    className={`flex cursor-pointer items-center justify-between rounded-control border p-3.5 ${
                      checked ? 'border-accent bg-accent-soft/60' : 'border-line-subtle bg-elevated/40'
                    }`}
                  >
                    <span className="font-semibold uppercase text-ink-primary">{key}</span>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => togglePillar(key)}
                      className="h-4 w-4 accent-[var(--accent-primary)]"
                    />
                  </label>
                );
              })}
            </div>
          </div>
        ) : null}

        {step === 2 ? (
          <div className="space-y-4">
            <p className="text-[13px] text-ink-secondary">
              Add competitor domains for comparative benchmarking (optional).
            </p>
            <div className="flex gap-2">
              <input
                value={competitorInput}
                onChange={(e) => setCompetitorInput(e.target.value)}
                onKeyDown={(e) => (e.key === 'Enter' ? (e.preventDefault(), addCompetitor()) : undefined)}
                placeholder="https://competitor.com"
                className="flex-1 rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
              />
              <button
                type="button"
                onClick={addCompetitor}
                className="rounded-control border border-line-subtle bg-elevated px-4 py-2 text-[13px] font-medium text-ink-primary hover:border-line-strong"
              >
                Add
              </button>
            </div>
            {competitors.length === 0 ? (
              <p className="text-[12px] text-ink-muted">No competitors configured.</p>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {competitors.map((c) => (
                  <li
                    key={c}
                    className="inline-flex items-center gap-2 rounded-control border border-line-subtle bg-elevated px-2.5 py-1 font-mono text-[12px]"
                  >
                    <span>{c}</span>
                    <button
                      type="button"
                      onClick={() => setCompetitors((prev) => prev.filter((x) => x !== c))}
                      className="text-ink-muted hover:text-[var(--sev-critical)]"
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : null}

        {step === 3 ? (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="wiz-profile" className="block text-[12px] font-medium text-ink-secondary">
                Crawl profile
              </label>
              <select
                id="wiz-profile"
                value={crawlProfile}
                onChange={(e) => setCrawlProfile(e.target.value as 'standard' | 'deep' | 'full_site')}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
              >
                <option value="standard">Standard</option>
                <option value="deep">Deep</option>
                <option value="full_site">Full Site Crawl (all discoverable pages)</option>
              </select>
            </div>
            <div>
              <label htmlFor="wiz-pages" className="block text-[12px] font-medium text-ink-secondary">
                Max crawl pages
              </label>
              <input
                id="wiz-pages"
                type="number"
                min={1}
                max={500}
                disabled={isFullSite}
                value={isFullSite ? '' : maxPages}
                placeholder={isFullSite ? 'Full site (no fixed page cap)' : undefined}
                onChange={(e) => setMaxPages(Math.max(1, Math.min(500, Number(e.target.value) || 1)))}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 font-mono text-[14px] disabled:bg-elevated disabled:text-ink-muted"
              />
            </div>
            <div>
              <label htmlFor="wiz-depth" className="block text-[12px] font-medium text-ink-secondary">
                Max crawl depth
              </label>
              <input
                id="wiz-depth"
                type="number"
                min={1}
                max={20}
                value={crawlDepth}
                onChange={(e) => setCrawlDepth(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 font-mono text-[14px]"
              />
            </div>
            <div>
              <label htmlFor="wiz-js" className="block text-[12px] font-medium text-ink-secondary">
                JavaScript rendering
              </label>
              <select
                id="wiz-js"
                value={jsRenderMode}
                onChange={(e) => setJsRenderMode(e.target.value as 'auto' | 'always' | 'off')}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
              >
                <option value="auto">Auto (render JS when needed)</option>
                <option value="always">Always (Playwright headless browser)</option>
                <option value="off">Off (static HTML only)</option>
              </select>
            </div>
          </div>
        ) : null}

        {step === 4 ? (
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="wiz-tier" className="block text-[12px] font-medium text-ink-secondary">
                  Audit Tier
                </label>
                <select
                  id="wiz-tier"
                  value={auditTier}
                  onChange={(e) => setAuditTier(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                >
                  <option value="basic">Basic (deterministic)</option>
                  <option value="starter">Starter</option>
                  <option value="growth">Growth</option>
                  <option value="premium">Premium</option>
                  <option value="enterprise">Enterprise (full workforce)</option>
                </select>
              </div>
              <div>
                <label htmlFor="wiz-voucher" className="block text-[12px] font-medium text-ink-secondary">
                  Voucher code (optional)
                </label>
                <input
                  id="wiz-voucher"
                  value={voucherCode}
                  onChange={(e) => setVoucherCode(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 font-mono text-[14px]"
                />
              </div>
            </div>
            <div className="rounded-control border border-line-subtle bg-elevated p-4 text-[13px]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-ink-secondary">Credit balance:</span>
                <span className="tabular-nums font-mono font-semibold text-ink-primary">
                  {balanceQuery.isLoading
                    ? 'Checking…'
                    : typeof (balanceQuery.data?.credits ?? balanceQuery.data?.balance) === 'number'
                      ? String(balanceQuery.data?.credits ?? balanceQuery.data?.balance)
                      : 'Unavailable'}
                </span>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
                <span className="text-ink-secondary">Live quote:</span>
                <span className="tabular-nums font-mono font-semibold text-ink-primary">
                  {quoteQuery.isLoading
                    ? 'Fetching quote…'
                    : quoteQuery.error
                      ? `Quote unavailable (${quoteQuery.error instanceof ApiError ? quoteQuery.error.detail : 'error'})`
                      : quoteQuery.data?.credits_required !== undefined
                        ? `${quoteQuery.data.credits_required} credits`
                        : 'Returned at execution'}
                </span>
              </div>
            </div>
          </div>
        ) : null}

        {step === 5 ? (
          <div className="space-y-4">
            <p className="text-[13px] text-ink-secondary">
              Exact JSON payload that will be submitted to <code className="font-mono">POST /api/v1/analyses</code>:
            </p>
            <pre className="overflow-x-auto rounded-control border border-line-subtle bg-elevated p-4 font-mono text-[12px] text-ink-primary">
              {JSON.stringify(payload, null, 2)}
            </pre>
            {submitMutation.error ? <ErrorState error={submitMutation.error} /> : null}
          </div>
        ) : null}

        <div className="mt-6 flex items-center justify-between border-t border-line-subtle pt-4">
          <button
            type="button"
            disabled={step === 0}
            onClick={() => setStep((s) => Math.max(0, s - 1))}
            className="rounded-control border border-line-subtle bg-surface px-4 py-2 text-[13px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-40"
          >
            Back
          </button>

          {step < STEPS.length - 1 ? (
            <button
              type="button"
              disabled={!canAdvance}
              onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}
              className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-40"
            >
              Next
            </button>
          ) : (
            <button
              type="button"
              disabled={submitMutation.isPending || !websiteUrl.trim()}
              onClick={() => submitMutation.mutate()}
              className="rounded-control bg-accent px-5 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {submitMutation.isPending ? 'Launching audit…' : 'Confirm & Launch Audit'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
