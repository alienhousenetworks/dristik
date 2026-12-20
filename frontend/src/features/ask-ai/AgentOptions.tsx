import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { integrationsApi } from '@/api/integrations';
import { ConnectDialog } from '@/features/integrations/ConnectDialog';
import { useNavigate } from '@/lib/projectRouting';
import { cn } from '@/lib/cn';
import type { AgentAction, AgentOption, AgentPrompt } from './api';
import { AuditProgressCard } from './AuditProgressCard';
import { useAskAiStore } from './askAiStore';

const CATALOG_KEY = ['integrations', 'catalog'];

/** The agent's buttons. Only the newest turn is clickable; older ones stay as a record. */
export function AgentOptions({
  prompt,
  projectId,
  active,
  onSend,
}: {
  prompt: AgentPrompt;
  projectId: string;
  active: boolean;
  onSend: (message: string, action?: AgentAction) => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const setPendingConnect = useAskAiStore((s) => s.setPendingConnect);
  const [connecting, setConnecting] = useState<string | null>(null);

  const catalog = useQuery({ queryKey: CATALOG_KEY, queryFn: integrationsApi.catalog, enabled: Boolean(connecting) });
  const provider = catalog.data?.providers.find((p) => p.key === connecting) ?? null;

  const choose = (option: AgentOption) => {
    if (option.provider) {
      // Kept for providers that sign in on their own page, which reloads the app.
      if (prompt.resume) {
        setPendingConnect({
          projectId, provider: option.provider, label: option.label.replace(/^Connect (now)?\s*/i, '') || 'The tool',
          action: prompt.resume, at: Date.now(),
        });
      }
      setConnecting(option.provider);
    } else if (option.href) navigate(option.href);
    else if (option.action) onSend(option.label, option.action);
    else if (option.message) onSend(option.message);
  };

  const closeConnect = async () => {
    const key = connecting;
    setConnecting(null);
    setPendingConnect(null);
    const fresh = await queryClient.fetchQuery({ queryKey: CATALOG_KEY, queryFn: integrationsApi.catalog, staleTime: 0 });
    const entry = fresh.providers.find((p) => p.key === key);
    if (entry?.connection && prompt.resume) onSend(`${entry.label} is connected`, prompt.resume);
  };

  return (
    <div className="space-y-2">
      {prompt.analysis_ids.map((id) => (
        <AuditProgressCard key={id} analysisId={id} />
      ))}
      {prompt.options.length > 0 ? (
        <div className="grid gap-1.5" role="group" aria-label="Choose what to do">
          {prompt.options.map((o) => (
            <button
              key={o.id}
              type="button"
              disabled={!active || Boolean(o.disabled_reason)}
              onClick={() => choose(o)}
              className={cn(
                'rounded-control border px-3 py-2 text-left transition-colors duration-micro disabled:cursor-not-allowed disabled:opacity-60',
                o.style === 'primary' && active && !o.disabled_reason
                  ? 'border-accent bg-accent-soft hover:bg-elevated'
                  : 'border-line-subtle bg-surface enabled:hover:border-accent',
              )}
            >
              <span className="block text-[13px] font-medium text-ink-primary">{o.label}</span>
              {o.description ? <span className="mt-0.5 block text-[12px] text-ink-secondary">{o.description}</span> : null}
              {o.disabled_reason ? (
                <span className="mt-0.5 block text-[12px] text-[var(--sev-high)]">{o.disabled_reason}</span>
              ) : null}
            </button>
          ))}
        </div>
      ) : null}
      {connecting && catalog.error ? (
        <p role="alert" className="text-[12px] text-[var(--sev-critical)]">The connection form could not be loaded. Try again.</p>
      ) : null}
      <ConnectDialog
        provider={provider}
        creditBalance={catalog.data?.credit_balance ?? null}
        open={Boolean(provider)}
        onClose={() => void closeConnect()}
      />
    </div>
  );
}
