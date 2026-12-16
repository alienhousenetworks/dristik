import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { Card, Pill } from './GeoSectionLayout';
import type { GeoAudit } from './geoTypes';

/**
 * Curate the questions a GEO audit asks AI platforms: approve or exclude each one, add a question after
 * a quality check, generate a fresh suite, and try one question across platforms before adding it.
 */

interface SuitePrompt {
  prompt_id: string;
  question: string;
  category: string;
  is_branded: boolean;
  approval_status: string;
  version: number;
  market?: string;
  language?: string;
}
interface LabResult {
  platform_id: string;
  display_name: string;
  status: string;
  model_version?: string;
  response?: { response_text?: string };
  response_text?: string | null;
  mentions?: { entity_name: string; is_target_brand: boolean }[];
  citations?: { url?: string }[];
  error?: string;
}

export const PROMPT_CATEGORIES = [
  'category_discovery', 'brand_discovery', 'product_discovery', 'comparison', 'recommendation', 'alternative_discovery',
  'problem_solving', 'purchase_research', 'trust_and_reputation', 'feature_discovery', 'local_discovery', 'expert_information',
] as const;

const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const btnQuiet = 'rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50';
const words = (s: string) => s.replace(/_/g, ' ');

export function GeoPromptSuitePanel({ audit }: { audit: GeoAudit }) {
  const qc = useQueryClient();
  const key = ['geo', 'prompt-suite', audit.audit_id];
  const prompts = useQuery({ queryKey: key, queryFn: () => api.get<{ prompts: SuitePrompt[] }>(`/geo/audits/${audit.audit_id}/prompts`) });
  const versions = useQuery({
    queryKey: [...key, 'versions'],
    queryFn: () => api.get<{ versions: { version: number; prompt_count: number }[]; total_prompts: number }>('/geo/prompts/versions', { audit_id: audit.audit_id }),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const setStatus = useMutation({
    mutationFn: (v: { p: SuitePrompt; status: 'approved' | 'excluded' }) =>
      api.post('/geo/prompts/approve', { prompt_id: v.p.prompt_id, approval_status: v.status, category: v.p.category, is_branded: v.p.is_branded }),
    onSuccess: refresh,
  });
  const [filter, setFilter] = useState<'all' | 'draft' | 'approved' | 'excluded'>('all');
  const brand = audit.brand_name || audit.domain;
  const items = (prompts.data?.prompts ?? []).filter((p) => filter === 'all' || p.approval_status === filter);

  return (
    <div className="space-y-4">
      <Card
        title="Question set"
        action={
          <span className="text-[12px] text-ink-muted">
            {versions.data ? `${versions.data.total_prompts} questions across ${versions.data.versions.length} version${versions.data.versions.length === 1 ? '' : 's'}` : null}
          </span>
        }
      >
        <p className="text-[12px] text-ink-secondary">Only approved questions are asked in the next GEO audit. Keep the set stable between audits so results stay comparable.</p>
        <div className="mt-2 flex gap-1" role="tablist" aria-label="Filter questions">
          {(['all', 'draft', 'approved', 'excluded'] as const).map((f) => (
            <button key={f} type="button" role="tab" aria-selected={filter === f} onClick={() => setFilter(f)} className={cn('rounded-control px-2.5 py-1 text-[12px]', filter === f ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated')}>
              {f === 'all' ? 'All' : f === 'draft' ? 'To review' : f.charAt(0).toUpperCase() + f.slice(1)}
            </button>
          ))}
        </div>
        {prompts.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {prompts.error ? <ErrorState error={prompts.error} /> : null}
        {setStatus.error ? <ErrorState error={setStatus.error} /> : null}
        <ul className="mt-2 max-h-96 divide-y divide-line-subtle overflow-y-auto text-[13px]">
          {items.map((p) => (
            <li key={p.prompt_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
              <span className="min-w-0 flex-1 text-ink-primary">{p.question}</span>
              <span className="text-[12px] text-ink-muted">{words(p.category)}{p.is_branded ? ' · branded' : ''} · v{p.version}</span>
              <Pill tone={p.approval_status === 'approved' ? 'good' : p.approval_status === 'excluded' ? 'bad' : 'neutral'}>{p.approval_status === 'draft' ? 'To review' : p.approval_status}</Pill>
              {p.approval_status !== 'approved' ? (
                <button type="button" className="text-[12px] text-accent hover:underline" onClick={() => setStatus.mutate({ p, status: 'approved' })}>Approve</button>
              ) : null}
              {p.approval_status !== 'excluded' ? (
                <button type="button" className="text-[12px] text-ink-secondary hover:underline" onClick={() => setStatus.mutate({ p, status: 'excluded' })}>Exclude</button>
              ) : null}
            </li>
          ))}
        </ul>
      </Card>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <AddQuestion audit={audit} brand={brand} existing={(prompts.data?.prompts ?? []).map((p) => p.question)} onDone={refresh} />
        <GenerateSuite audit={audit} brand={brand} nextVersion={Math.max(0, ...(versions.data?.versions ?? []).map((v) => v.version)) + 1} onDone={refresh} />
      </div>
      <TryQuestion audit={audit} brand={brand} />
    </div>
  );
}

function AddQuestion({ audit, brand, existing, onDone }: { audit: GeoAudit; brand: string; existing: string[]; onDone: () => void }) {
  const [question, setQuestion] = useState('');
  const [category, setCategory] = useState<string>('category_discovery');
  const [branded, setBranded] = useState(false);
  const check = useMutation({
    mutationFn: () => api.post<{ valid: boolean; quality_flags: string[]; normalized_question: string }>('/geo/prompts/validate', { question, brand_name: brand, category, is_branded: branded, existing_questions: existing }),
  });
  const add = useMutation({
    mutationFn: () => api.post('/geo/prompts/approve', { audit_id: audit.audit_id, question, category, is_branded: branded, approval_status: 'approved', target_brand: brand }),
    onSuccess: () => {
      setQuestion('');
      check.reset();
      onDone();
    },
  });
  return (
    <Card title="Add a question">
      <form
        className="space-y-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (check.data?.valid) add.mutate();
          else check.mutate();
        }}
      >
        <input className={input} aria-label="Question" placeholder="What is the best payroll software for small agencies?" value={question} onChange={(e) => { setQuestion(e.target.value); check.reset(); }} required minLength={6} />
        <div className="flex flex-wrap items-center gap-3">
          <select className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]" aria-label="Category" value={category} onChange={(e) => { setCategory(e.target.value); check.reset(); }}>
            {PROMPT_CATEGORIES.map((c) => <option key={c} value={c}>{words(c)}</option>)}
          </select>
          <label className="flex items-center gap-1.5 text-[12px] text-ink-secondary">
            <input type="checkbox" checked={branded} onChange={(e) => { setBranded(e.target.checked); check.reset(); }} /> Mentions {brand}
          </label>
          <button type="submit" className={btnQuiet} disabled={check.isPending || add.isPending || question.trim().length < 6}>
            {check.data?.valid ? (add.isPending ? 'Adding…' : 'Add and approve') : check.isPending ? 'Checking…' : 'Check question'}
          </button>
        </div>
      </form>
      {check.data ? (
        check.data.valid ? (
          <p className="mt-2 text-[12px] text-status-ok">Looks good.</p>
        ) : (
          <ul className="mt-2 list-disc pl-5 text-[12px] text-status-degraded">
            {check.data.quality_flags.map((f) => <li key={f}>{words(f)}</li>)}
          </ul>
        )
      ) : null}
      {check.error || add.error ? <ErrorState error={check.error ?? add.error} /> : null}
    </Card>
  );
}

function GenerateSuite({ audit, brand, nextVersion, onDone }: { audit: GeoAudit; brand: string; nextVersion: number; onDone: () => void }) {
  const [industry, setIndustry] = useState('');
  const [products, setProducts] = useState('');
  const [competitors, setCompetitors] = useState('');
  const gen = useMutation({
    mutationFn: () =>
      api.post<{ count: number; version: number }>('/geo/prompts/generate', {
        audit_id: audit.audit_id,
        domain: audit.domain,
        brand_name: brand,
        version: nextVersion,
        industry,
        products: products.split(',').map((x) => x.trim()).filter(Boolean),
        competitors: competitors.split(',').map((x) => x.trim()).filter(Boolean),
      }),
    onSuccess: onDone,
  });
  return (
    <Card title="Generate a question set">
      <p className="text-[12px] text-ink-secondary">Writes buyer questions across all 12 categories as drafts to review. Nothing is asked until you approve it.</p>
      <form
        className="mt-2 space-y-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          gen.mutate();
        }}
      >
        <input className={input} aria-label="Industry" placeholder="Industry, e.g. B2B payroll software" value={industry} onChange={(e) => setIndustry(e.target.value)} />
        <input className={input} aria-label="Products" placeholder="Products or services, comma separated" value={products} onChange={(e) => setProducts(e.target.value)} />
        <input className={input} aria-label="Competitors" placeholder="Competitors, comma separated" value={competitors} onChange={(e) => setCompetitors(e.target.value)} />
        <button type="submit" className={btnQuiet} disabled={gen.isPending}>{gen.isPending ? 'Generating…' : 'Generate drafts'}</button>
      </form>
      {gen.data ? <p className="mt-2 text-[12px] text-status-ok">{gen.data.count} draft questions added as version {gen.data.version}.</p> : null}
      {gen.error ? <ErrorState error={gen.error} /> : null}
    </Card>
  );
}

function TryQuestion({ audit, brand }: { audit: GeoAudit; brand: string }) {
  const [prompt, setPrompt] = useState('');
  const run = useMutation({
    mutationFn: () => api.post<{ results: LabResult[] }>('/geo/prompts/run', { audit_id: audit.audit_id, prompt, brand_name: brand, domain: audit.domain }),
  });
  const results = run.data?.results ?? [];
  return (
    <Card title="Try a question now">
      <p className="text-[12px] text-ink-secondary">Asks the configured AI platforms once and shows their answers side by side. Personal details are removed before sending. Each run costs API credits.</p>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          run.mutate();
        }}
      >
        <input className={`${input} min-w-[240px] flex-1`} aria-label="Question to try" value={prompt} onChange={(e) => setPrompt(e.target.value)} minLength={6} required />
        <button type="submit" className={btnQuiet} disabled={run.isPending}>{run.isPending ? 'Asking…' : 'Ask'}</button>
      </form>
      {run.error ? <ErrorState error={run.error} /> : null}
      {results.length ? (
        <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
          {results.map((r) => {
            const text = r.response?.response_text ?? r.response_text;
            const mentioned = (r.mentions ?? []).some((m) => m.is_target_brand);
            return (
              <div key={r.platform_id} className="rounded-control border border-line-subtle p-3 text-[13px]">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ink-primary">{r.display_name}</span>
                  {r.model_version ? <span className="text-[12px] text-ink-muted">{r.model_version}</span> : null}
                  {r.status === 'OBSERVED' ? <Pill tone={mentioned ? 'good' : 'warn'}>{mentioned ? `${brand} mentioned` : `${brand} not mentioned`}</Pill> : <Pill>{words(r.status.toLowerCase())}</Pill>}
                </div>
                {text ? <p className="max-h-48 overflow-y-auto whitespace-pre-wrap text-ink-secondary">{text}</p> : <p className="text-ink-muted">{r.error ?? 'No answer.'}</p>}
                {(r.citations ?? []).length ? <p className="mt-1 text-[12px] text-ink-muted">{r.citations!.length} sources cited</p> : null}
              </div>
            );
          })}
        </div>
      ) : null}
    </Card>
  );
}
