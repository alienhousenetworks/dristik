import { useState } from 'react';
import {
  Brain,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Loader2,
  Radio,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const handleCopy = () => {
    void navigator.clipboard?.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <button
      type="button"
      onClick={handleCopy}
      className="inline-flex items-center gap-1 rounded border border-line-subtle px-1.5 py-0.5 font-mono text-[10px] text-ink-muted hover:text-ink-primary"
      title="Copy to clipboard"
    >
      {copied ? <Check className="h-2.5 w-2.5 text-[var(--status-ok)]" /> : <Copy className="h-2.5 w-2.5" />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  );
}

export function LLMCallInspector() {
  const llmCalls = useLiveAuditStore((s) => s.llmCalls);
  const llmCallOrder = useLiveAuditStore((s) => s.llmCallOrder);
  const selectedCallId = useLiveAuditStore((s) => s.selectedCallId);
  const followLiveCall = useLiveAuditStore((s) => s.followLiveCall);
  const selectCall = useLiveAuditStore((s) => s.selectCall);
  const setFollowLiveCall = useLiveAuditStore((s) => s.setFollowLiveCall);

  const [showSystemPrompt, setShowSystemPrompt] = useState(true);
  const [showThinking, setShowThinking] = useState(true);

  const latestCallId = llmCallOrder[llmCallOrder.length - 1];
  const activeCall =
    (selectedCallId ? llmCalls[selectedCallId] : null) ??
    (latestCallId ? llmCalls[latestCallId] : null) ??
    null;

  if (!activeCall) {
    return (
      <section
        aria-label="LLM Call Inspector"
        className="flex h-full min-h-[540px] flex-col items-center justify-center rounded-card border border-line-subtle bg-surface p-8 text-center"
      >
        <Cpu className="h-7 w-7 text-ink-muted" />
        <p className="mt-3 text-[13px] font-medium text-ink-primary">Waiting for LLM calls…</p>
        <p className="mt-1 max-w-md text-[11.5px] text-ink-muted">
          As specialist agents invoke models, the exact prompt sent, provider/model used, permitted
          reasoning summary, and live response will appear here side by side.
        </p>
      </section>
    );
  }

  const formattedOutput = (() => {
    const raw = activeCall.content || '';
    if (!raw.trim()) return '';
    try {
      return JSON.stringify(JSON.parse(raw), null, 2);
    } catch {
      return raw;
    }
  })();

  return (
    <section
      aria-label="LLM Call Inspector"
      className="flex h-full min-h-[540px] flex-col overflow-hidden rounded-card border border-line-subtle bg-surface"
    >
      {/* Top Metadata Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated/60 px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-[11px] font-semibold text-ink-primary">
            {activeCall.callId}
          </span>
          <span className="rounded bg-accent-soft px-2 py-0.5 font-mono text-[10.5px] font-semibold text-accent">
            {activeCall.provider}
          </span>
          <span className="rounded border border-line-subtle bg-canvas px-2 py-0.5 font-mono text-[10.5px] text-ink-primary">
            {activeCall.model}
          </span>
          {activeCall.agentName ? (
            <span className="font-mono text-[10.5px] text-ink-muted">
              · {activeCall.agentName}
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-2">
          {activeCall.status === 'running' ? (
            <span className="inline-flex items-center gap-1 rounded bg-accent-soft px-2 py-0.5 font-mono text-[10px] text-accent">
              <Loader2 className="h-2.5 w-2.5 animate-spin" />
              Streaming
            </span>
          ) : activeCall.status === 'failed' ? (
            <span className="inline-flex items-center gap-1 rounded bg-[var(--status-error)]/15 px-2 py-0.5 font-mono text-[10px] text-[var(--status-error)]">
              <XCircle className="h-2.5 w-2.5" />
              Failed
            </span>
          ) : (
            <span className="font-mono text-[10.5px] text-ink-muted">
              {activeCall.durationMs ? `${(activeCall.durationMs / 1000).toFixed(2)}s` : 'Done'}
              {activeCall.totalTokens > 0 ? ` · ${activeCall.totalTokens.toLocaleString()} tok` : ''}
            </span>
          )}

          <button
            type="button"
            onClick={() => setFollowLiveCall(!followLiveCall)}
            className={cn(
              'inline-flex items-center gap-1 rounded-[6px] border px-2 py-1 text-[11px] font-medium transition-colors',
              followLiveCall
                ? 'border-accent bg-accent-soft text-accent'
                : 'border-line-subtle bg-surface text-ink-secondary hover:text-ink-primary',
            )}
          >
            <Radio className="h-3 w-3" />
            {followLiveCall ? 'Following Live' : 'Follow Live'}
          </button>
        </div>
      </div>

      {/* Split Prompt In | Model Out */}
      <div className="grid flex-1 grid-cols-1 divide-y divide-line-subtle overflow-hidden lg:grid-cols-2 lg:divide-x lg:divide-y-0">
        {/* LEFT: 01 · PROMPT IN */}
        <div className="flex min-h-0 flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-line-subtle/70 bg-canvas/50 px-3 py-2">
            <span className="font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-secondary">
              01 · Prompt In
            </span>
            <CopyButton text={`${activeCall.systemPrompt}\n\n${activeCall.userPrompt}`} />
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto p-3">
            <div className="rounded-control border border-line-subtle bg-canvas/70">
              <button
                type="button"
                onClick={() => setShowSystemPrompt((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-1.5 text-left font-mono text-[10.5px] text-ink-secondary"
              >
                <span className="inline-flex items-center gap-1">
                  {showSystemPrompt ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                  System Prompt
                </span>
                <span className="text-[10px] text-ink-muted">
                  {activeCall.systemPrompt.length.toLocaleString()} chars
                </span>
              </button>
              {showSystemPrompt ? (
                <pre className="max-h-44 overflow-auto whitespace-pre-wrap border-t border-line-subtle/60 p-2.5 font-mono text-[11px] leading-relaxed text-ink-secondary">
                  {activeCall.systemPrompt || '(none)'}
                </pre>
              ) : null}
            </div>

            <div className="rounded-control border border-line-subtle bg-canvas/70">
              <div className="flex items-center justify-between border-b border-line-subtle/60 px-2.5 py-1.5 font-mono text-[10.5px] text-ink-secondary">
                <span>User Prompt</span>
                <span className="text-[10px] text-ink-muted">
                  {activeCall.userPrompt.length.toLocaleString()} chars
                </span>
              </div>
              <pre className="max-h-[340px] overflow-auto whitespace-pre-wrap p-2.5 font-mono text-[11px] leading-relaxed text-ink-primary">
                {activeCall.userPrompt || '(empty)'}
              </pre>
            </div>
          </div>
        </div>

        {/* RIGHT: 02 · MODEL OUT */}
        <div className="flex min-h-0 flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-line-subtle/70 bg-canvas/50 px-3 py-2">
            <span className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-secondary">
              <Sparkles className="h-3 w-3 text-accent" />
              02 · Model Out
            </span>
            <CopyButton text={formattedOutput || activeCall.thinking || ''} />
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto p-3">
            {activeCall.thinking ? (
              <div className="rounded-control border border-accent/35 bg-accent-soft/15">
                <button
                  type="button"
                  onClick={() => setShowThinking((v) => !v)}
                  className="flex w-full items-center justify-between px-2.5 py-1.5 text-left font-mono text-[10.5px] text-accent"
                >
                  <span className="inline-flex items-center gap-1.5">
                    {showThinking ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                    <Brain className="h-3 w-3" />
                    Model Reasoning / Activity Summary
                  </span>
                </button>
                {showThinking ? (
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap border-t border-accent/20 p-2.5 font-mono text-[11px] leading-relaxed text-ink-secondary">
                    {activeCall.thinking}
                  </pre>
                ) : null}
              </div>
            ) : null}

            {activeCall.error ? (
              <div className="rounded-control border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 p-3 font-mono text-[11px] text-[var(--status-error)]">
                {activeCall.error}
              </div>
            ) : null}

            <div className="rounded-control border border-line-subtle bg-canvas/70">
              <div className="flex items-center justify-between border-b border-line-subtle/60 px-2.5 py-1.5 font-mono text-[10.5px] text-ink-secondary">
                <span>Response Output</span>
                <span className="text-[10px] text-ink-muted">
                  {activeCall.completionTokens > 0
                    ? `${activeCall.completionTokens.toLocaleString()} out tok`
                    : `${activeCall.content.length.toLocaleString()} chars`}
                </span>
              </div>
              <pre className="max-h-[360px] overflow-auto whitespace-pre-wrap p-2.5 font-mono text-[11px] leading-relaxed text-ink-primary">
                {formattedOutput || (activeCall.status === 'running' ? 'Waiting for model response…' : '(empty response)')}
              </pre>
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Call History Strip */}
      <div className="border-t border-line-subtle bg-elevated/40 px-3 py-2">
        <div className="flex items-center gap-2 overflow-x-auto">
          <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-ink-muted">
            History ({llmCallOrder.length})
          </span>
          {llmCallOrder.map((cid) => {
            const c = llmCalls[cid];
            if (!c) return null;
            const isSelected = cid === activeCall.callId;
            return (
              <button
                key={cid}
                type="button"
                onClick={() => selectCall(cid)}
                className={cn(
                  'inline-flex shrink-0 items-center gap-1.5 rounded border px-2 py-1 font-mono text-[10.5px] transition-colors',
                  isSelected
                    ? 'border-accent bg-accent-soft text-accent'
                    : 'border-line-subtle bg-surface text-ink-secondary hover:text-ink-primary',
                )}
              >
                {c.status === 'running' ? (
                  <Loader2 className="h-2.5 w-2.5 animate-spin text-accent" />
                ) : c.status === 'failed' ? (
                  <XCircle className="h-2.5 w-2.5 text-[var(--status-error)]" />
                ) : null}
                <span>{cid}</span>
                <span className="text-[9.5px] text-ink-muted">{c.model.split('/').pop()}</span>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
