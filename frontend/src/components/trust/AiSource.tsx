import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';

/**
 * Shared AI-vs-deterministic provenance UI.
 * Every AI-dependent output shows where it came from and, when the AI did not
 * produce it, the exact reason returned by the backend.
 */

export type AiSourceKind = 'ai' | 'deterministic' | 'ai_failed' | 'not_configured';

const TONES: Record<AiSourceKind, string> = {
  ai: 'border-[var(--prov-ai)]/40 bg-[var(--prov-ai-bg)] text-[var(--prov-ai)]',
  deterministic: 'border-[var(--prov-python)]/30 bg-[var(--prov-python-bg)] text-[var(--prov-python)]',
  ai_failed: 'border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] text-[var(--sev-high)]',
  not_configured: 'border-line-subtle bg-elevated text-ink-secondary',
};

const LABELS: Record<AiSourceKind, string> = {
  ai: 'AI',
  deterministic: 'Deterministic · no AI',
  ai_failed: 'AI failed',
  not_configured: 'AI not configured',
};

export function AiSourceBadge({ kind, label, title }: { kind: AiSourceKind; label?: string; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        'inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-medium',
        TONES[kind],
      )}
    >
      {label ?? LABELS[kind]}
    </span>
  );
}

/** Inline "why the AI output is missing" line. Renders nothing when there is no reason. */
export function AiFailureReason({ reason, prefix = 'Why no AI output' }: { reason?: string | null; prefix?: string }) {
  if (!reason) return null;
  return (
    <div className="rounded-control border border-[var(--sev-high)]/25 bg-[var(--sev-high-bg)] px-3 py-1.5 text-[11.5px] text-ink-primary">
      <span className="font-semibold text-[var(--sev-high)]">{prefix}: </span>
      <span className="break-words font-mono">{humanizeAiReason(reason)}</span>
    </div>
  );
}

/** Two-column legend explaining which numbers come from AI and which do not. */
export function AiLegend({ ai, deterministic }: { ai: ReactNode; deterministic: ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-2 rounded-control border border-line-subtle bg-elevated/50 p-3 text-[12px] text-ink-secondary md:grid-cols-2">
      <div className="flex gap-2">
        <AiSourceBadge kind="deterministic" />
        <span>{deterministic}</span>
      </div>
      <div className="flex gap-2">
        <AiSourceBadge kind="ai" label="Uses AI" />
        <span>{ai}</span>
      </div>
    </div>
  );
}

/** Adds a plain-language hint in front of known backend reason codes, keeping the raw text. */
export function humanizeAiReason(reason: string): string {
  const r = reason.trim();
  const hints: Array<[RegExp, string]> = [
    [/no_llm_key|no api key/i, 'No API key for the main LLM provider'],
    [/budget_cap|budget_exceeded|max_model_calls_reached|max_cost_usd_reached/i, 'The page-based AI call limit for this audit was used up'],
    [/max_page_tokens_reached/i, 'The page is too large for its AI token limit'],
    [/tier_has_no_ai_budget/i, 'This audit tier does not include AI'],
    [/rate.?limit|429/i, 'Provider rate limit'],
    [/401|unauthori[sz]ed|invalid.?api.?key|authentication/i, 'Provider rejected the API key'],
    [/402|insufficient.?(quota|credit|balance)|billing/i, 'Provider account has no credit/quota'],
    [/timeout|timed out|504/i, 'Provider timed out'],
    [/404|model_not_found|does not exist/i, 'Model name not found at provider'],
    [/USE_LLM_SANDBOX_SYNTHESIS/i, 'AI synthesis switched off in settings'],
    [/no atomic claims|keyword matching/i, 'Crawl had no extractable facts, so AI was not used'],
    [/no crawled evidence retrieved/i, 'No site evidence for this question, so AI was not asked'],
  ];
  const hit = hints.find(([re]) => re.test(r));
  return hit ? `${hit[1]} (${r})` : r;
}

/** Groups reasons into [reason, count] pairs, most frequent first. */
export function groupReasons(reasons: Array<string | null | undefined>): Array<[string, number]> {
  const m = new Map<string, number>();
  for (const raw of reasons) {
    const r = (raw ?? '').trim();
    if (!r) continue;
    m.set(r, (m.get(r) ?? 0) + 1);
  }
  return [...m.entries()].sort((a, b) => b[1] - a[1]);
}
