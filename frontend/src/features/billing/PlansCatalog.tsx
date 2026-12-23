import { Check, Minus } from 'lucide-react';

/* ------------------------------------------------------------------ */
/* Types: shape of GET /payments/plans                                 */
/* ------------------------------------------------------------------ */

type FeatureValue = string | number | boolean | null | undefined;

export interface AuditTier {
  id: string;
  rank?: number;
  name: string;
  tagline?: string;
  badge?: string;
  popular?: boolean;
  base_credits?: number;
  credits_per_page?: number;
  sample_10_pages_credits?: number;
  sample_10_pages_inr?: number;
  sample_10_pages_usd?: number;
  features?: Record<string, FeatureValue>;
  included_highlights?: string[];
  locked_highlights?: string[];
  pricing_model?: string;
  page_packs?: EnterprisePagePack[];
  overage_inr_per_page?: number;
}

export interface EnterprisePagePack {
  pages: number;
  name: string;
  price_inr: number;
  price_display?: string;
  deep_price_inr?: number;
  per_page_inr?: number;
  credits?: number;
  allowances?: {
    sonnet_full_rewrites?: number;
    sonnet_section_fixes?: number;
    template_copy_slots?: number;
    geo_questions?: number;
    competitors?: number;
    competitor_pages_each?: number;
    light_checks?: number;
    inventory_cap?: number;
    deep_pdfs?: number;
    template_sampling?: boolean;
  };
}

export interface CreditPack {
  id: string;
  name: string;
  credits: number;
  price_inr: number;
  price_display?: string;
  effective_inr_per_credit?: number;
  discount_pct?: number;
  badge?: string;
  popular?: boolean;
}

export interface CatalogPlan {
  id: string;
  name: string;
  price_inr?: number;
  price_display?: string;
  billing_period?: string;
  badge?: string;
  description?: string;
  popular?: boolean;
  deliverables?: string[];
}

export interface DepthCatalog {
  light?: { name?: string; price?: string; description?: string };
  deep?: { name?: string; price?: string; description?: string };
}

export interface PlansResponse {
  audit_depths?: DepthCatalog;
  audit_tiers?: AuditTier[];
  credit_packs?: CreditPack[];
  one_time_audits?: CatalogPlan[];
  continuous_monitoring?: CatalogPlan[];
  default_flagship?: string;
  currency?: string;
  gst_rate?: number;
  value_proposition?: string;
}

/* ------------------------------------------------------------------ */
/* Formatting                                                          */
/* ------------------------------------------------------------------ */

const inr = (n?: number, decimals = 0) =>
  typeof n === 'number'
    ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: decimals }).format(n)
    : '—';

const KNOWN: Record<string, string> = {
  none: '—',
  deterministic: 'Rule-based fixes',
  deterministic_only: 'Rule-based only',
  ai_pr_sync: 'AI patches + PR sync',
  cross_provider: 'Cross-provider review',
  single_provider: 'Single-provider review',
  exec_pdf_template: 'Executive PDF',
  full_5_5_deep: 'All 5 books, deep',
  frontier_all: 'Frontier models',
  tiered_frontier: 'Frontier strategy + fast page analysis',
  exec_pair_ai: 'Executive PDF + deck',
  full_5_5_standard: 'All 5 books, standard',
  ai_patch_pack: 'AI patch pack',
  standard: 'Standard',
  deep: 'Deep',
};

function humanizeToken(v: string): string {
  if (KNOWN[v]) return KNOWN[v];
  const s = v
    .replace(/_/g, ' ')
    .trim()
    .replace(/\b(ai|aeo|geo|seo|cro|pdf|ppt|pptx|pr)\b/gi, (m) => m.toUpperCase());
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Rows of the comparison table: label + how to read the raw feature value. */
const FEATURE_ROWS: Array<{ key: string; label: string; fmt?: (v: FeatureValue) => string }> = [
  { key: 'max_pages', label: 'Pages per audit', fmt: (v) => (typeof v === 'number' ? `Up to ${v}` : '—') },
  { key: 'specialist_limit', label: 'AI specialists', fmt: (v) => (typeof v === 'number' && v > 0 ? `Up to ${v}` : '—') },
  { key: 'ai_depth_mode', label: 'AI depth' },
  { key: 'enable_ai_verifier', label: 'AI evidence verifier' },
  { key: 'critic_mode', label: 'Critic review' },
  { key: 'aeo_question_count', label: 'AEO buyer questions', fmt: (v) => (typeof v === 'number' && v > 0 ? String(v) : '—') },
  { key: 'enable_live_geo_probes', label: 'Live AI engine probes' },
  { key: 'enable_ga4_gsc', label: 'GA4 & Search Console' },
  { key: 'enable_psi_crux', label: 'PageSpeed / CrUX field data' },
  { key: 'enable_competitor_bakeoff', label: 'Competitor bake-off' },
  {
    key: 'copywriting_page_cap',
    label: 'AI copywriting',
    fmt: (v) => (v === -1 ? 'Unlimited' : typeof v === 'number' && v > 0 ? `Up to ${v} pages` : '—'),
  },
  { key: 'remediation_mode', label: 'Remediation' },
  { key: 'enable_patch_pack_download', label: 'Patch pack download' },
  { key: 'report_documents_mode', label: 'PDF reports' },
  { key: 'enable_pptx_download', label: 'PowerPoint deck' },
  { key: 'white_label_enabled', label: 'White label' },
];

function FeatureCell({ value, fmt }: { value: FeatureValue; fmt?: (v: FeatureValue) => string }) {
  if (typeof value === 'boolean') {
    return value ? (
      <Check className="mx-auto h-4 w-4 text-status-ok" aria-label="Included" />
    ) : (
      <Minus className="mx-auto h-4 w-4 text-ink-muted/50" aria-label="Not included" />
    );
  }
  const text = fmt ? fmt(value) : typeof value === 'string' ? humanizeToken(value) : value == null ? '—' : String(value);
  return <span className={text === '—' ? 'text-ink-muted/60' : 'text-ink-primary'}>{text}</span>;
}

/* ------------------------------------------------------------------ */
/* Sections                                                            */
/* ------------------------------------------------------------------ */

function SectionTitle({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="mb-3">
      <h2 className="text-[15px] font-semibold text-ink-primary">{title}</h2>
      {hint ? <p className="mt-0.5 text-[12px] text-ink-muted">{hint}</p> : null}
    </div>
  );
}

function TierCard({ tier }: { tier: AuditTier }) {
  const highlight = Boolean(tier.popular);
  return (
    <article
      className={`relative flex flex-col rounded-card border bg-surface p-4 ${
        highlight ? 'border-accent shadow-[0_0_0_1px_var(--accent-primary)]' : 'border-line-subtle'
      }`}
    >
      {highlight ? (
        <span className="absolute -top-2.5 left-4 rounded-full bg-accent px-2 py-0.5 text-[10px] font-semibold text-white">
          Most popular
        </span>
      ) : null}
      <div className="text-[11px] font-medium text-ink-muted">{tier.badge}</div>
      <h3 className="mt-0.5 text-[15px] font-semibold text-ink-primary">{tier.name}</h3>
      {tier.tagline ? <p className="mt-1 min-h-[48px] text-[12px] leading-snug text-ink-secondary">{tier.tagline}</p> : null}

      {tier.pricing_model === 'enterprise_page_pack' && tier.page_packs?.length ? (
        <div className="mt-3 border-t border-line-subtle pt-3">
          <div className="text-[12px] text-ink-secondary">Fixed-price page packs</div>
          <ul className="mt-1 space-y-0.5 text-[12px]">
            {tier.page_packs.map((p) => (
              <li key={p.pages} className="flex justify-between gap-2 tabular-nums">
                <span className="text-ink-secondary">{p.pages.toLocaleString('en-IN')} pages</span>
                <b className="text-ink-primary">{p.price_display ?? inr(p.price_inr)}</b>
              </li>
            ))}
          </ul>
          {typeof tier.overage_inr_per_page === 'number' ? (
            <div className="mt-1.5 rounded-control bg-elevated px-2 py-1 text-[11.5px] text-ink-secondary">
              Extra pages {inr(tier.overage_inr_per_page)} each, or the next pack if cheaper
            </div>
          ) : null}
        </div>
      ) : (
      <div className="mt-3 border-t border-line-subtle pt-3">
        <div className="flex items-baseline gap-1">
          <span className="text-[22px] font-semibold tabular-nums text-ink-primary">{tier.base_credits ?? '—'}</span>
          <span className="text-[12px] text-ink-muted">credits base</span>
        </div>
        <div className="text-[12px] text-ink-secondary">
          + {tier.credits_per_page ?? '—'} credit{tier.credits_per_page === 1 ? '' : 's'} per page
        </div>
        {typeof tier.sample_10_pages_credits === 'number' ? (
          <div className="mt-1.5 rounded-control bg-elevated px-2 py-1 text-[11.5px] text-ink-secondary">
            10-page audit: <b className="tabular-nums text-ink-primary">{tier.sample_10_pages_credits} credits</b> ≈{' '}
            {inr(tier.sample_10_pages_inr)}
          </div>
        ) : null}
      </div>
      )}

      {tier.included_highlights?.length ? (
        <ul className="mt-3 space-y-1.5 text-[12px] text-ink-primary">
          {tier.included_highlights.map((h) => (
            <li key={h} className="flex gap-1.5">
              <Check className="mt-0.5 h-3.5 w-3.5 flex-none text-status-ok" />
              <span>{h}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {tier.locked_highlights?.length ? (
        <ul className="mt-2 space-y-1.5 text-[12px] text-ink-muted">
          {tier.locked_highlights.map((h) => (
            <li key={h} className="flex gap-1.5">
              <Minus className="mt-0.5 h-3.5 w-3.5 flex-none" />
              <span>{h}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}

function ComparisonTable({ tiers }: { tiers: AuditTier[] }) {
  const rows = FEATURE_ROWS.filter((r) => tiers.some((t) => t.features && r.key in t.features));
  if (!rows.length) return null;
  return (
    <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
      <table className="w-full min-w-[720px] border-collapse text-[12px]">
        <thead>
          <tr className="border-b border-line-subtle text-left">
            <th className="sticky left-0 bg-surface px-4 py-2.5 font-medium text-ink-muted">Feature</th>
            {tiers.map((t) => (
              <th key={t.id} className="px-3 py-2.5 text-center font-semibold text-ink-primary">
                {t.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line-subtle">
          {rows.map((r) => (
            <tr key={r.key}>
              <td className="sticky left-0 bg-surface px-4 py-2 text-ink-secondary">{r.label}</td>
              {tiers.map((t) => (
                <td key={t.id} className="px-3 py-2 text-center">
                  <FeatureCell value={t.features?.[r.key]} fmt={r.fmt} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EnterprisePacksTable({ packs }: { packs: EnterprisePagePack[] }) {
  const n = (v?: number) => (typeof v === 'number' ? v.toLocaleString('en-IN') : '—');
  const rows: Array<{ label: string; value: (p: EnterprisePagePack) => string }> = [
    { label: 'Light price (excl. GST)', value: (p) => p.price_display ?? inr(p.price_inr) },
    { label: 'Deep price (excl. GST)', value: (p) => inr(p.deep_price_inr) },
    { label: 'Per page', value: (p) => inr(p.per_page_inr) },
    { label: 'Credits', value: (p) => n(p.credits) },
    { label: 'Sonnet full rewrites', value: (p) => n(p.allowances?.sonnet_full_rewrites) },
    { label: 'Sonnet section fixes', value: (p) => n(p.allowances?.sonnet_section_fixes) },
    { label: 'Template copy (Sonnet writes, Luna fills)', value: (p) => n(p.allowances?.template_copy_slots) },
    { label: 'Live GEO questions (6 engines)', value: (p) => n(p.allowances?.geo_questions) },
    {
      label: 'Competitors',
      value: (p) => `${n(p.allowances?.competitors)} × ${n(p.allowances?.competitor_pages_each)} pages`,
    },
    { label: 'Deep only: light checks (HTTP only)', value: (p) => n(p.allowances?.light_checks) },
    { label: 'Deep only: URL inventory', value: (p) => n(p.allowances?.inventory_cap) },
    { label: 'Deep only: deep-audited PDFs', value: (p) => n(p.allowances?.deep_pdfs) },
    { label: 'Deep only: template sampling', value: () => 'Yes' },
  ];
  return (
    <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
      <table className="w-full min-w-[720px] border-collapse text-[12px]">
        <thead>
          <tr className="border-b border-line-subtle text-left">
            <th className="sticky left-0 bg-surface px-4 py-2.5 font-medium text-ink-muted">Pack</th>
            {packs.map((p) => (
              <th key={p.pages} className="px-3 py-2.5 text-center font-semibold text-ink-primary">
                {p.pages.toLocaleString('en-IN')} pages
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line-subtle">
          {rows.map((r) => (
            <tr key={r.label}>
              <td className="sticky left-0 bg-surface px-4 py-2 text-ink-secondary">{r.label}</td>
              {packs.map((p) => (
                <td key={p.pages} className="px-3 py-2 text-center tabular-nums text-ink-primary">
                  {r.value(p)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface BuyProps {
  onBuy?: (planId: string) => void;
  /** Plan id of the purchase in progress. */
  buying?: string;
}

function BuyButton({ id, name, label, onBuy, buying }: BuyProps & { id: string; name: string; label: string }) {
  if (!onBuy) return null;
  return (
    <button
      type="button"
      aria-label={`${label}: ${name}`}
      disabled={buying !== undefined}
      onClick={() => onBuy(id)}
      className="mt-3 w-full rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
    >
      {buying === id ? 'Processing…' : label}
    </button>
  );
}

function CreditPacks({ packs, ...buy }: { packs: CreditPack[] } & BuyProps) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      {packs.map((p) => (
        <div
          key={p.id}
          className={`rounded-card border bg-surface p-4 ${p.popular ? 'border-accent' : 'border-line-subtle'}`}
        >
          <div className="text-[11px] font-medium text-ink-muted">{p.badge}</div>
          <div className="mt-1 text-[20px] font-semibold tabular-nums text-ink-primary">
            {p.credits.toLocaleString('en-IN')} <span className="text-[12px] font-normal text-ink-muted">credits</span>
          </div>
          <div className="text-[14px] font-medium text-ink-primary">{p.price_display ?? inr(p.price_inr)}</div>
          <div className="mt-1 text-[11.5px] text-ink-muted">
            {typeof p.effective_inr_per_credit === 'number' ? `${inr(p.effective_inr_per_credit, 2)} per credit` : null}
            {p.discount_pct ? <span className="ml-1 font-medium text-status-ok">· {p.discount_pct}% off</span> : null}
          </div>
          <BuyButton id={p.id} name={p.name} label="Buy" {...buy} />
        </div>
      ))}
    </div>
  );
}

function PlanList({ plans, ...buy }: { plans: CatalogPlan[] } & BuyProps) {
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
      {plans.map((p) => (
        <article
          key={p.id}
          className={`flex flex-col rounded-card border bg-surface p-4 ${p.popular ? 'border-accent' : 'border-line-subtle'}`}
        >
          {p.badge ? <div className="text-[11px] font-medium text-ink-muted">{p.badge}</div> : null}
          <h3 className="mt-0.5 text-[14px] font-semibold text-ink-primary">{p.name}</h3>
          <div className="mt-1 text-[16px] font-semibold tabular-nums text-ink-primary">
            {p.price_display ?? inr(p.price_inr)}
          </div>
          {p.description ? <p className="mt-1.5 text-[12px] leading-snug text-ink-secondary">{p.description}</p> : null}
          {p.deliverables?.length ? (
            <details className="mt-2 text-[12px]">
              <summary className="cursor-pointer select-none font-medium text-accent">
                {p.deliverables.length} deliverable{p.deliverables.length === 1 ? '' : 's'}
              </summary>
              <ul className="mt-1.5 space-y-1 text-ink-primary">
                {p.deliverables.map((d) => (
                  <li key={d} className="flex gap-1.5">
                    <Check className="mt-0.5 h-3.5 w-3.5 flex-none text-status-ok" />
                    <span>{d}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
          <BuyButton id={p.id} name={p.name} label="Buy one month" {...buy} />
        </article>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Page body                                                           */
/* ------------------------------------------------------------------ */

export function PlansCatalog({ data, ...buy }: { data: PlansResponse } & BuyProps) {
  const tiers = [...(data.audit_tiers ?? [])].sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0));
  const enterprise = tiers.find((t) => t.pricing_model === 'enterprise_page_pack');
  const gst = typeof data.gst_rate === 'number' && data.gst_rate > 0 ? `Prices exclude ${Math.round(data.gst_rate * 100)}% GST.` : null;

  return (
    <div className="space-y-8">
      {data.value_proposition ? (
        <p className="max-w-3xl text-[13px] leading-relaxed text-ink-secondary">{data.value_proposition}</p>
      ) : null}

      {tiers.length ? (
        <section>
          <SectionTitle
            title="Audit tiers"
            hint={`Each audit costs a base fee plus a per-page charge in credits.${gst ? ` ${gst}` : ''}`}
          />
          <div className="grid grid-cols-1 gap-4 pt-2 md:grid-cols-2 xl:grid-cols-5">
            {tiers.map((t) => (
              <TierCard key={t.id} tier={t} />
            ))}
          </div>
        </section>
      ) : null}

      {tiers.length ? (
        <section>
          <SectionTitle title="Compare tiers" hint="What each tier unlocks in a single audit." />
          <ComparisonTable tiers={tiers} />
        </section>
      ) : null}

      {enterprise?.page_packs?.length ? (
        <section>
          <SectionTitle
            title="Enterprise page packs"
            hint={`Pack prices are the Light version; Deep is +40% and switches on the deep-only rows. Pages over 8,000 words use 1 extra page credit per 8,000 words (max 3); failed pages are free. Extra pages ${inr(enterprise.overage_inr_per_page)} each. Prices exclude 18% GST.`}
          />
          <EnterprisePacksTable packs={enterprise.page_packs} />
        </section>
      ) : null}

      {data.audit_depths?.light || data.audit_depths?.deep ? (
        <section>
          <SectionTitle title="Light or Deep" hint="Every tier is available in two versions." />
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {(['light', 'deep'] as const).map((k) => {
              const d = data.audit_depths?.[k];
              return d ? (
                <div key={k} className="rounded-card border border-line-subtle bg-surface p-4">
                  <h3 className="text-[14px] font-semibold text-ink-primary">{d.name}</h3>
                  <div className="mt-1 text-[14px] font-medium text-ink-primary">{d.price}</div>
                  <p className="mt-1.5 text-[12px] leading-snug text-ink-secondary">{d.description}</p>
                </div>
              ) : null;
            })}
          </div>
        </section>
      ) : null}

      {data.credit_packs?.length ? (
        <section>
          <SectionTitle title="Credit packs" hint="Prepaid credits used to run audits at any tier." />
          <CreditPacks packs={data.credit_packs} {...buy} />
        </section>
      ) : null}

      {data.one_time_audits?.length ? (
        <section>
          <SectionTitle title="One-time audits" hint="Fixed-price audits with a defined set of deliverables." />
          <PlanList plans={data.one_time_audits} />
        </section>
      ) : null}

      {data.continuous_monitoring?.length ? (
        <section>
          <SectionTitle title="Continuous monitoring" hint="Recurring audits with regression alerts." />
          <PlanList plans={data.continuous_monitoring} {...buy} />
        </section>
      ) : null}
    </div>
  );
}
