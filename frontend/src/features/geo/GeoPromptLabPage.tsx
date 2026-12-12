import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Sparkles, Play, Plus, Trash2, ShieldCheck, ShoppingBag, MessageSquareText, ExternalLink } from 'lucide-react';
import { api } from '@/api/client';
import { useProjectStore } from '@/stores/projectStore';
import { MeasurementBadge as StatusBadge } from '@/components/measurement/MetricCard';
import type { MeasurementStatus } from '@/components/measurement/types';

type Tab = 'prompt-lab' | 'narratives' | 'brand-facts' | 'shopping';

/** Response shapes from app/workspace/{prompts,narrative_drivers,brand_facts}.py and app/research/shopping.py. */
interface TrackedPrompt {
  prompt_id: string;
  prompt_text: string;
  category: string;
  intent: string;
  market: string;
  language: string;
  tracking_frequency: string;
  created_at: string;
  latest_runs: { engine_id: string; brand_mentioned: number | boolean; brand_cited: number | boolean; observed_at: string }[];
}

interface PromptTestRun {
  run_id?: string;
  engine_id: string;
  engine_name: string;
  testing_mode: string;
  is_live: boolean;
  raw_content: string;
  brand_mentioned?: boolean;
  brand_cited?: boolean;
  cited_urls?: string[];
  competitors_mentioned?: string[];
  latency_ms: number;
  error: string | null;
  observed_at?: string;
}

interface PromptTest {
  status: string;
  reason?: string;
  prompt_text: string;
  observed_at?: string;
  results: PromptTestRun[];
}

interface NarrativeTheme {
  theme_id: string;
  label: string;
  positive_count: number;
  negative_count: number;
  neutral_count: number;
  total_mentions: number;
  evidence: { polarity: string; sentence: string; engine: string; prompt: string; cited_urls: string[] }[];
}

interface NarrativeDrivers {
  status: string;
  reason: string | null;
  answers_analyzed: number;
  themes: NarrativeTheme[];
}

interface FactVerification {
  fact_id: string;
  category: string;
  subject: string;
  expected_value: string;
  source_url: string | null;
  verdict: string;
  verified_in_count: number;
  contradicted_in_count: number;
}

interface BrandFacts {
  facts: unknown[];
  verification: { status: string; reason: string | null; facts_count: number; answers_checked: number; results: FactVerification[] };
}

interface ShoppingVisibility {
  ai_shopping: { status: string; reason: string | null; answers_analyzed: number; brand_shortlist_rate_pct: number | null };
  google_shopping: {
    query: string;
    meta?: { status: string; reason?: string | null };
    total_products?: number;
    brand_share_pct: number | null;
    merchant_leaderboard: { merchant: string; listings: number; share_pct: number }[];
  } | null;
}

export function GeoPromptLabPage() {
  const activeProjectId = useProjectStore((s) => s.activeProjectId);
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>('prompt-lab');

  const [promptInput, setPromptInput] = useState('');
  const [category, setCategory] = useState('commercial');
  const [factSubject, setFactSubject] = useState('');
  const [factClaim, setFactClaim] = useState('');
  const [factExpected, setFactExpected] = useState('');
  const [factDisallowed, setFactDisallowed] = useState('');
  const [factCategory, setFactCategory] = useState('pricing');
  const [shoppingQuery, setShoppingQuery] = useState('');
  const [submittedShopQ, setSubmittedShopQ] = useState('');

  const promptsQ = useQuery({
    queryKey: ['geo-prompts', activeProjectId],
    enabled: Boolean(activeProjectId && tab === 'prompt-lab'),
    queryFn: () => api.get<{ prompts: TrackedPrompt[] }>(`/projects/${activeProjectId}/geo/prompts`),
  });

  const addPromptMut = useMutation({
    mutationFn: () =>
      api.post<unknown>(`/projects/${activeProjectId}/geo/prompts`, { prompt_text: promptInput.trim(), category }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['geo-prompts', activeProjectId] });
    },
  });

  const testPromptMut = useMutation({
    mutationFn: (payload: { prompt_text: string; prompt_id?: string }) =>
      api.post<PromptTest>(`/projects/${activeProjectId}/geo/prompts/test`, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['geo-prompts', activeProjectId] });
    },
  });

  const delPromptMut = useMutation({
    mutationFn: (promptId: string) =>
      api.delete<{ deleted: boolean }>(`/projects/${activeProjectId}/geo/prompts/${promptId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['geo-prompts', activeProjectId] }),
  });

  const narrativesQ = useQuery({
    queryKey: ['geo-narratives', activeProjectId],
    enabled: Boolean(activeProjectId && tab === 'narratives'),
    queryFn: () => api.get<NarrativeDrivers>(`/projects/${activeProjectId}/geo/narrative-drivers`),
  });

  const factsQ = useQuery({
    queryKey: ['geo-brand-facts', activeProjectId],
    enabled: Boolean(activeProjectId && tab === 'brand-facts'),
    queryFn: () => api.get<BrandFacts>(`/projects/${activeProjectId}/geo/brand-facts`),
  });

  const addFactMut = useMutation({
    mutationFn: () =>
      api.post<unknown>(`/projects/${activeProjectId}/geo/brand-facts`, {
        category: factCategory,
        subject: factSubject.trim(),
        claim: factClaim.trim(),
        expected_value: factExpected.trim(),
        disallowed_values: factDisallowed.trim(),
      }),
    onSuccess: () => {
      setFactSubject('');
      setFactClaim('');
      setFactExpected('');
      setFactDisallowed('');
      qc.invalidateQueries({ queryKey: ['geo-brand-facts', activeProjectId] });
    },
  });

  const delFactMut = useMutation({
    mutationFn: (factId: string) =>
      api.delete<{ deleted: boolean }>(`/projects/${activeProjectId}/geo/brand-facts/${factId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['geo-brand-facts', activeProjectId] }),
  });

  const shoppingQ = useQuery({
    queryKey: ['geo-shopping', activeProjectId, submittedShopQ],
    enabled: Boolean(activeProjectId && tab === 'shopping'),
    queryFn: () =>
      api.get<ShoppingVisibility>(
        `/projects/${activeProjectId}/geo/shopping-visibility`,
        submittedShopQ ? { query: submittedShopQ } : undefined,
      ),
  });

  if (!activeProjectId) {
    return <div className="p-6 text-sm text-text-secondary">Select a project to use the GEO Prompt Lab &amp; AI Intelligence tools.</div>;
  }

  return (
    <div className="space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold text-text-primary flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-accent" /> GEO Prompt Lab, Narrative Drivers, Fact Graph &amp; Shopping
        </h1>
        <p className="text-xs text-text-secondary mt-1">
          Test buyer prompts live across configured AI engines, inspect evidence-linked narratives, verify canonical brand facts, and monitor shopping visibility.
        </p>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-border pb-2">
        {([
          ['prompt-lab', 'Prompt Test Lab'],
          ['narratives', 'Narrative Drivers'],
          ['brand-facts', 'Canonical Brand Fact Graph'],
          ['shopping', 'Shopping Visibility'],
        ] as [Tab, string][]).map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
              tab === id ? 'bg-accent text-white' : 'bg-surface-elevated text-text-secondary hover:text-text-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'prompt-lab' && (
        <div className="space-y-4">
          <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
            <div className="flex flex-wrap gap-2">
              <input
                value={promptInput}
                onChange={(e) => setPromptInput(e.target.value)}
                placeholder="Ask a live buyer question (e.g., What is the best enterprise SEO platform for agencies?)"
                className="flex-1 min-w-[260px] rounded-lg border border-border bg-surface-elevated px-3 py-2 text-sm text-text-primary"
              />
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="rounded-lg border border-border bg-surface-elevated px-3 py-2 text-xs text-text-primary"
              >
                <option value="commercial">Commercial</option>
                <option value="comparison">Comparison</option>
                <option value="best_of">Best-of</option>
                <option value="alternatives">Alternatives</option>
                <option value="pricing">Pricing</option>
                <option value="informational">Informational</option>
              </select>
              <button
                disabled={promptInput.trim().length < 4 || testPromptMut.isPending}
                onClick={() => testPromptMut.mutate({ prompt_text: promptInput.trim() })}
                className="rounded-lg bg-accent px-3 py-2 text-xs font-medium text-white flex items-center gap-1.5 disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" /> {testPromptMut.isPending ? 'Running…' : 'Test Live'}
              </button>
              <button
                disabled={promptInput.trim().length < 4 || addPromptMut.isPending}
                onClick={() => addPromptMut.mutate()}
                className="rounded-lg border border-border bg-surface-elevated px-3 py-2 text-xs font-medium text-text-primary flex items-center gap-1.5 disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" /> Save Prompt
              </button>
            </div>

            {testPromptMut.data && (
              <div className="space-y-3 pt-2 border-t border-border">
                <div className="flex items-center gap-2 text-xs">
                  <StatusBadge status={(testPromptMut.data.status || 'NOT_MEASURED') as MeasurementStatus} />
                  <span className="text-text-secondary">{testPromptMut.data.reason || `Observed across ${(testPromptMut.data.results || []).length} engine(s)`}</span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {(testPromptMut.data.results || []).map((r) => (
                    <div key={r.run_id} className="rounded-lg border border-border bg-surface-elevated p-3 space-y-2">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold text-text-primary">{r.engine_name}</span>
                        <span className="text-[11px] font-mono text-text-secondary">{r.testing_mode}</span>
                      </div>
                      <div className="flex flex-wrap gap-1.5 text-[11px]">
                        <span className={`px-2 py-0.5 rounded ${r.brand_mentioned ? 'bg-emerald-500/15 text-emerald-400' : 'bg-surface text-text-secondary'}`}>
                          {r.brand_mentioned ? 'Brand Mentioned' : 'Not Mentioned'}
                        </span>
                        <span className={`px-2 py-0.5 rounded ${r.brand_cited ? 'bg-emerald-500/15 text-emerald-400' : 'bg-surface text-text-secondary'}`}>
                          {r.brand_cited ? 'Brand Cited' : 'Not Cited'}
                        </span>
                      </div>
                      {r.error ? (
                        <div className="text-xs text-red-400">{r.error}</div>
                      ) : (
                        <p className="text-xs text-text-secondary whitespace-pre-wrap max-h-48 overflow-y-auto">{r.raw_content}</p>
                      )}
                      {r.cited_urls && r.cited_urls.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {r.cited_urls.slice(0, 5).map((u: string) => (
                            <a key={u} href={u} target="_blank" rel="noreferrer" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                              {u.replace(/^https?:\/\//, '').slice(0, 32)} <ExternalLink className="h-2.5 w-2.5" />
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-border bg-surface p-4">
            <h2 className="text-sm font-medium text-text-primary mb-3">Tracked Project Prompts</h2>
            {promptsQ.isLoading && <div className="text-xs text-text-secondary">Loading prompts…</div>}
            {!promptsQ.isLoading && (promptsQ.data?.prompts || []).length === 0 && (
              <div className="text-xs text-text-secondary">No tracked prompts yet. Add one above to monitor AI visibility over time.</div>
            )}
            <div className="divide-y divide-border">
              {(promptsQ.data?.prompts || []).map((p) => (
                <div key={p.prompt_id} className="py-2.5 flex items-center justify-between gap-3">
                  <div>
                    <div className="text-xs font-medium text-text-primary">{p.prompt_text}</div>
                    <div className="text-[11px] text-text-secondary">
                      {p.category} · {p.market} · {p.tracking_frequency} · {(p.latest_runs || []).length} run(s)
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => testPromptMut.mutate({ prompt_text: p.prompt_text, prompt_id: p.prompt_id })}
                      className="rounded border border-border px-2.5 py-1 text-xs text-text-primary hover:bg-surface-elevated"
                    >
                      Run Now
                    </button>
                    <button
                      onClick={() => delPromptMut.mutate(p.prompt_id)}
                      className="rounded border border-border p-1 text-text-secondary hover:text-red-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === 'narratives' && (
        <div className="space-y-4">
          {narrativesQ.isLoading && <div className="text-xs text-text-secondary">Analyzing stored AI answers…</div>}
          {narrativesQ.data && (
            <>
              <div className="flex items-center gap-2 text-xs">
                <StatusBadge status={(narrativesQ.data.status || 'NOT_MEASURED') as MeasurementStatus} />
                <span className="text-text-secondary">
                  {narrativesQ.data.reason || `Analyzed ${narrativesQ.data.answers_analyzed} stored AI answer(s).`}
                </span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {(narrativesQ.data.themes || []).map((t) => (
                  <div key={t.theme_id} className="rounded-xl border border-border bg-surface p-4 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-text-primary flex items-center gap-1.5">
                        <MessageSquareText className="h-4 w-4 text-accent" /> {t.label}
                      </span>
                      <span className="text-xs text-text-secondary">
                        +{t.positive_count} / -{t.negative_count} / ~{t.neutral_count}
                      </span>
                    </div>
                    <div className="space-y-1.5">
                      {(t.evidence || []).slice(0, 3).map((ev, idx) => (
                        <div key={idx} className="rounded-lg bg-surface-elevated p-2 text-xs">
                          <div className="text-text-primary">“{ev.sentence}”</div>
                          <div className="text-[11px] text-text-secondary mt-0.5">
                            {ev.engine} · {ev.polarity} · {ev.prompt}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'brand-facts' && (
        <div className="space-y-4">
          <form
            className="grid grid-cols-1 md:grid-cols-6 gap-2 rounded-xl border border-border bg-surface p-4"
            onSubmit={(e) => {
              e.preventDefault();
              addFactMut.mutate();
            }}
          >
            <select
              value={factCategory}
              onChange={(e) => setFactCategory(e.target.value)}
              className="rounded-lg border border-border bg-surface-elevated px-2.5 py-1.5 text-xs text-text-primary"
            >
              <option value="pricing">Pricing</option>
              <option value="product">Product</option>
              <option value="compliance">Compliance</option>
              <option value="leadership">Leadership</option>
              <option value="positioning">Positioning</option>
              <option value="integrations">Integrations</option>
            </select>
            <input
              value={factSubject}
              onChange={(e) => setFactSubject(e.target.value)}
              placeholder="Subject (e.g. Starter Plan)"
              required
              className="rounded-lg border border-border bg-surface-elevated px-2.5 py-1.5 text-xs text-text-primary"
            />
            <input
              value={factClaim}
              onChange={(e) => setFactClaim(e.target.value)}
              placeholder="Canonical claim"
              required
              className="rounded-lg border border-border bg-surface-elevated px-2.5 py-1.5 text-xs text-text-primary"
            />
            <input
              value={factExpected}
              onChange={(e) => setFactExpected(e.target.value)}
              placeholder="Expected value (e.g. $49/mo)"
              required
              className="rounded-lg border border-border bg-surface-elevated px-2.5 py-1.5 text-xs text-text-primary"
            />
            <input
              value={factDisallowed}
              onChange={(e) => setFactDisallowed(e.target.value)}
              placeholder="Outdated values (comma-sep)"
              className="rounded-lg border border-border bg-surface-elevated px-2.5 py-1.5 text-xs text-text-primary"
            />
            <button
              type="submit"
              disabled={addFactMut.isPending}
              className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white flex items-center justify-center gap-1"
            >
              <ShieldCheck className="h-3.5 w-3.5" /> Save Fact
            </button>
          </form>

          {factsQ.data && (
            <div className="rounded-xl border border-border bg-surface divide-y divide-border">
              {(factsQ.data.verification?.results || []).length === 0 ? (
                <div className="p-4 text-xs text-text-secondary">
                  {factsQ.data.verification?.reason || 'No canonical brand facts defined yet.'}
                </div>
              ) : (
                factsQ.data.verification.results.map((f) => (
                  <div key={f.fact_id} className="p-3 flex items-center justify-between gap-4">
                    <div>
                      <div className="text-xs font-medium text-text-primary">
                        [{f.category}] {f.subject} — Expected: <span className="text-accent">{f.expected_value}</span>
                      </div>
                      <div className="text-[11px] text-text-secondary">
                        Verified in {f.verified_in_count} answer(s) · Contradicted in {f.contradicted_in_count} answer(s)
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span
                        className={`text-[11px] font-mono px-2 py-0.5 rounded ${
                          f.verdict === 'VERIFIED'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : f.verdict === 'CONTRADICTED'
                            ? 'bg-red-500/15 text-red-400'
                            : 'bg-surface-elevated text-text-secondary'
                        }`}
                      >
                        {f.verdict}
                      </span>
                      <button
                        onClick={() => delFactMut.mutate(f.fact_id)}
                        className="rounded border border-border p-1 text-text-secondary hover:text-red-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}

      {tab === 'shopping' && (
        <div className="space-y-4">
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setSubmittedShopQ(shoppingQuery.trim());
            }}
          >
            <input
              value={shoppingQuery}
              onChange={(e) => setShoppingQuery(e.target.value)}
              placeholder="Search Google Shopping product query (e.g. lab grown diamond ring)"
              className="flex-1 rounded-lg border border-border bg-surface px-3 py-1.5 text-sm text-text-primary"
            />
            <button type="submit" className="rounded-lg bg-accent px-4 py-1.5 text-xs font-medium text-white flex items-center gap-1.5">
              <ShoppingBag className="h-3.5 w-3.5" /> Check Shopping
            </button>
          </form>

          {shoppingQ.data && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="rounded-xl border border-border bg-surface p-4 space-y-2">
                <h3 className="text-sm font-medium text-text-primary">AI Shopping Recommendations (Observed)</h3>
                <div className="flex items-center gap-2 text-xs">
                  <StatusBadge status={(shoppingQ.data.ai_shopping?.status || 'NOT_MEASURED') as MeasurementStatus} />
                  <span className="text-text-secondary">
                    {shoppingQ.data.ai_shopping?.reason ||
                      `Brand shortlist rate: ${shoppingQ.data.ai_shopping?.brand_shortlist_rate_pct ?? '—'}% (${shoppingQ.data.ai_shopping?.answers_analyzed} answers)`}
                  </span>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-surface p-4 space-y-2">
                <h3 className="text-sm font-medium text-text-primary">Google Shopping Merchant Leaderboard (ESTIMATED_THIRD_PARTY)</h3>
                {!shoppingQ.data.google_shopping ? (
                  <div className="text-xs text-text-secondary">Enter a product query above to inspect Google Shopping listings.</div>
                ) : (
                  <>
                    <div className="flex items-center gap-2 text-xs">
                      <StatusBadge status={(shoppingQ.data.google_shopping.meta?.status || 'NOT_MEASURED') as MeasurementStatus} />
                      <span className="text-text-secondary">
                        {shoppingQ.data.google_shopping.meta?.reason ||
                          `Own brand share: ${shoppingQ.data.google_shopping.brand_share_pct}% (${shoppingQ.data.google_shopping.total_products} listings)`}
                      </span>
                    </div>
                    {(shoppingQ.data.google_shopping.merchant_leaderboard || []).length > 0 && (
                      <div className="divide-y divide-border text-xs">
                        {shoppingQ.data.google_shopping.merchant_leaderboard.map((m) => (
                          <div key={m.merchant} className="py-1.5 flex justify-between">
                            <span className="text-text-primary">{m.merchant}</span>
                            <span className="text-text-secondary">{m.listings} ({m.share_pct}%)</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
