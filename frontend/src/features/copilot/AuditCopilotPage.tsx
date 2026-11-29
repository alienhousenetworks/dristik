import { useMemo, useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Send } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { AiStatusBanner } from '@/components/trust/IntegrityStrip';
import { ErrorState } from '@/components/states/DataStates';
import { useAnalysesList } from '@/features/dashboard/api';

interface LocalMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  citations?: string[];
}

export function AuditCopilotPage() {
  const [params, setParams] = useSearchParams();
  const [prompt, setPrompt] = useState('');
  const [messages, setMessages] = useState<LocalMessage[]>([]);

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const chatMutation = useMutation({
    mutationFn: (question: string) =>
      api.post<{ answer?: string; response?: string; citations?: string[] }>(
        `/analyses/${selectedAuditId}/copilot`,
        { question, message: question },
      ),
    onSuccess: (res) => {
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: res.answer ?? res.response ?? 'No response returned.',
          citations: res.citations,
        },
      ]);
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const q = prompt.trim();
    if (!q || !selectedAuditId) return;
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', content: q }]);
    setPrompt('');
    chatMutation.mutate(q);
  };

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <PageHeader
        title="Audit Copilot"
        description="Ask questions grounded in a selected audit. Conversation history is stored on this device only."
        actions={
          analyses.length > 0 ? (
            <select
              aria-label="Select audit context for Copilot"
              value={selectedAuditId ?? ''}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                next.set('audit', e.target.value);
                setParams(next, { replace: true });
              }}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[12px]"
            >
              {analyses.map((a) => (
                <option key={a.analysis_id} value={a.analysis_id}>
                  {a.domain} · {a.status}
                </option>
              ))}
            </select>
          ) : null
        }
      />

      <div className="flex items-center justify-between gap-2">
        <AiStatusBanner mode="ai_generated" />
        <span className="text-[11px] text-ink-muted">
          Device-local session (no server conversation persistence)
        </span>
      </div>

      <div className="flex min-h-[420px] flex-col rounded-card border border-line-subtle bg-surface">
        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {messages.length === 0 ? (
            <div className="py-16 text-center text-[13px] text-ink-muted">
              Ask about critical findings, score deductions, or remediation priorities for the selected audit.
            </div>
          ) : (
            messages.map((m) => (
              <div
                key={m.id}
                className={`max-w-2xl rounded-card px-4 py-3 text-[13px] ${
                  m.role === 'user'
                    ? 'ml-auto bg-accent text-white'
                    : 'border border-[var(--prov-ai)]/30 bg-[var(--prov-ai-bg)] text-ink-primary'
                }`}
              >
                <p className="whitespace-pre-wrap">{m.content}</p>
                {m.citations?.length ? (
                  <div className="mt-2 flex flex-wrap gap-1.5 border-t border-line-subtle pt-1.5 font-mono text-[10px]">
                    {m.citations.map((c) => (
                      <span key={c} className="rounded bg-surface px-1.5 py-0.5 text-ink-secondary">
                        {c}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>
            ))
          )}
          {chatMutation.error ? <ErrorState error={chatMutation.error} /> : null}
        </div>

        <form
          onSubmit={handleSubmit}
          className="flex items-center gap-2 border-t border-line-subtle p-3"
        >
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={!selectedAuditId || chatMutation.isPending}
            placeholder={
              selectedAuditId
                ? 'Ask a question grounded in this audit…'
                : 'Select an audit first…'
            }
            className="flex-1 rounded-control border border-line-subtle bg-elevated px-3 py-2 text-[13px]"
          />
          <button
            type="submit"
            disabled={!selectedAuditId || !prompt.trim() || chatMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            {chatMutation.isPending ? 'Thinking…' : 'Send'}
          </button>
        </form>
      </div>
    </div>
  );
}
