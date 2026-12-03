import { useMemo } from 'react';
import { AiFailureReason, AiLegend, AiSourceBadge, groupReasons, humanizeAiReason } from '@/components/trust/AiSource';
import type { GeoWorkspaceData } from './useGeoWorkspaceData';
import type { GeoAudit, GeoPlatform, GeoPromptRun } from './geoTypes';

/** Env vars the backend reads for each GEO platform (app/geo/adapters/registry.py). */
export const GEO_PLATFORM_KEYS: Record<string, string> = {
  chatgpt: 'AI_CITATION_CHATGPT_API_KEY or OPENAI_API_KEY',
  openai: 'AI_CITATION_CHATGPT_API_KEY or OPENAI_API_KEY',
  perplexity: 'AI_CITATION_PERPLEXITY_API_KEY or PERPLEXITY_API_KEY',
  gemini: 'AI_CITATION_GEMINI_API_KEY or GEMINI_API_KEY',
  claude: 'AI_CITATION_CLAUDE_API_KEY or ANTHROPIC_API_KEY',
  grok: 'XAI_API_KEY',
  deepseek: 'DEEPSEEK_API_KEY',
  groq: 'GROQ_API_KEY',
  copilot: 'Copilot endpoint + key',
};

export function notConfiguredReason(pid: string): string {
  const key = GEO_PLATFORM_KEYS[pid.toLowerCase()];
  return key
    ? `No credentials for ${pid}. Set ${key} (or DATAFORSEO_LOGIN + DATAFORSEO_PASSWORD) on the backend, then re-run the GEO audit.`
    : `No credentials configured for ${pid}; this platform was not queried.`;
}

/** Exact failure reasons per platform, grouped from the stored prompt runs. */
export function usePlatformFailureReasons(data: GeoWorkspaceData): Record<string, Array<[string, number]>> {
  const runsById = data.responsesQuery.data?.runs_by_id;
  return useMemo(() => {
    const byPid: Record<string, Array<string | null | undefined>> = {};
    for (const run of Object.values(runsById ?? {}) as GeoPromptRun[]) {
      if (run.status === 'OBSERVED') continue;
      const reason = run.error_message || run.fallback_reason || (run.status ? `status ${run.status} (no error text returned by provider)` : null);
      (byPid[run.platform_id] ||= []).push(reason);
    }
    return Object.fromEntries(Object.entries(byPid).map(([pid, rs]) => [pid, groupReasons(rs)]));
  }, [runsById]);
}

function platformKind(p: GeoPlatform): 'ai' | 'ai_failed' | 'not_configured' {
  if (p.data_quality_state === 'OBSERVED') return 'ai';
  if (p.data_quality_state === 'NOT_CONFIGURED') return 'not_configured';
  return 'ai_failed';
}

/**
 * Top-of-workspace panel: which GEO numbers are AI vs deterministic, and the
 * exact reason each AI platform failed or was skipped.
 */
export function GeoAiStatusPanel({ data, audit }: { data: GeoWorkspaceData; audit: GeoAudit }) {
  const platforms = data.platformsQuery.data?.platforms ?? [];
  const reasons = usePlatformFailureReasons(data);
  const known = new Set(platforms.map((p) => p.platform_id));
  const unconfiguredOnly = (audit.platforms_unconfigured ?? []).filter((pid) => !known.has(pid));
  const auditLimits = (audit.limitations ?? []).filter((l) => /provider|credential|ai|llm|budget|orchestrator/i.test(l));

  return (
    <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold text-ink-primary">What is AI and what is not</h3>
        <span className="font-mono text-[11px] text-ink-muted">
          AI prompts ok {audit.prompts_succeeded ?? 0}/{audit.prompts_planned ?? 0}
          {audit.prompts_failed ? ` · failed ${audit.prompts_failed}` : ''}
        </span>
      </div>
      <AiLegend
        deterministic={
          <>
            <b>System A · Readiness</b> (Readiness, Entities, Knowledge Graph, AI Crawler Access): computed by Python from
            your crawled pages and robots.txt. These work without any AI key.
          </>
        }
        ai={
          <>
            <b>System B · Observed</b> (Visibility, Platforms, Prompts, Citations, Competitors, Sentiment, Share of Voice):
            real answers from external AI platforms (ChatGPT, Gemini, Perplexity, Claude…). Each one needs its own API key.
          </>
        }
      />

      {data.platformsQuery.isLoading ? (
        <p className="text-[12px] text-ink-muted">Loading AI platform status…</p>
      ) : (
        <ul className="divide-y divide-line-subtle">
          {platforms.map((p) => {
            const kind = platformKind(p);
            const list = reasons[p.platform_id] ?? [];
            return (
              <li key={p.platform_id} className="space-y-1.5 py-2">
                <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                  <span className="font-semibold text-ink-primary">{p.display_name || p.platform_id}</span>
                  <span className="font-mono text-[11px] text-ink-muted">{p.active_model || 'model unknown'}</span>
                  <AiSourceBadge
                    kind={kind}
                    label={
                      kind === 'ai'
                        ? `AI ok · ${p.prompts_succeeded ?? 0}/${p.prompts_attempted ?? 0} prompts`
                        : kind === 'not_configured'
                          ? 'Not configured'
                          : `AI failed · ${p.prompts_failed ?? 0}/${p.prompts_attempted ?? 0} prompts`
                    }
                  />
                </div>
                {kind === 'not_configured' ? <AiFailureReason prefix="Reason" reason={notConfiguredReason(p.platform_id)} /> : null}
                {kind !== 'not_configured' && list.length > 0 ? (
                  <ul className="space-y-1">
                    {list.slice(0, 3).map(([r, n]) => (
                      <li key={r}>
                        <AiFailureReason prefix={`${n}× failed`} reason={r} />
                      </li>
                    ))}
                  </ul>
                ) : null}
                {kind === 'ai_failed' && list.length === 0 && data.responsesQuery.isLoading ? (
                  <p className="text-[11px] text-ink-muted">Loading failure reasons…</p>
                ) : null}
              </li>
            );
          })}
          {unconfiguredOnly.map((pid) => (
            <li key={pid} className="space-y-1.5 py-2">
              <div className="flex items-center gap-2 text-[12.5px]">
                <span className="font-semibold text-ink-primary">{pid}</span>
                <AiSourceBadge kind="not_configured" label="Not configured" />
              </div>
              <AiFailureReason prefix="Reason" reason={notConfiguredReason(pid)} />
            </li>
          ))}
          {platforms.length === 0 && unconfiguredOnly.length === 0 ? (
            <li className="py-2">
              <AiFailureReason
                prefix="No AI platform ran"
                reason={auditLimits[0] ?? 'This audit recorded no AI platform runs. Observed (System B) sections stay empty.'}
              />
            </li>
          ) : null}
        </ul>
      )}

      {auditLimits.length > 0 && platforms.length > 0 ? (
        <ul className="space-y-1 text-[11.5px] text-ink-secondary">
          {auditLimits.map((l) => (
            <li key={l} className="font-mono">• {humanizeAiReason(l)}</li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
