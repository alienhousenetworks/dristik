import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { Check, LayoutDashboard, MessageSquarePlus, Mic, MicOff, Paperclip, Send, Sparkles, TriangleAlert, X } from 'lucide-react';
import { useLogicalLocation } from '@/lib/projectRouting';
import { ErrorState } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import {
  type AgentAction,
  type ArtifactSpec,
  type AskAiAttachment,
  type AskAiChatResponse,
  useAskAiChat,
  useAskAiSession,
  useAskAiSessions,
} from './api';
import { AgentOptions } from './AgentOptions';
import { useAskAiStore } from './askAiStore';
import { ChatText } from './ChatText';

const STARTERS = [
  'Audit my website',
  'What should I fix first?',
  'Why are we not getting more customers from Google?',
  'What can you do for me?',
];

interface Turn {
  role: 'user' | 'assistant';
  content: string;
  response?: Partial<AskAiChatResponse>;
}

/** The conversation itself, used by the Ask AI page and by the side panel on every other page. */
export function AskAiChat({
  projectId,
  projectName,
  activeArtifact,
  onArtifact,
  onNewChat,
  className,
}: {
  projectId: string;
  projectName: string;
  activeArtifact?: ArtifactSpec | null;
  /** Shows a dashboard the AI built. */
  onArtifact: (artifact: ArtifactSpec) => void;
  onNewChat?: () => void;
  className?: string;
}) {
  const { pathname } = useLogicalLocation();
  const sessionId = useAskAiStore((s) => s.sessions[projectId] ?? null);
  const setSession = useAskAiStore((s) => s.setSession);
  const autoSend = useAskAiStore((s) => s.autoSend);
  const takeAutoSend = useAskAiStore((s) => s.takeAutoSend);

  const [input, setInput] = useState('');
  const [simpleMode, setSimpleMode] = useState(true);
  /** Exchanges from this visit, each shown until the stored conversation includes it. */
  const [recent, setRecent] = useState<{ user: string; response?: AskAiChatResponse }[]>([]);
  const [attachments, setAttachments] = useState<AskAiAttachment[]>([]);
  const [attachError, setAttachError] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const speechRef = useRef<{ stop: () => void } | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const speechCtor =
    typeof window !== 'undefined'
      ? (window as unknown as { SpeechRecognition?: new () => unknown; webkitSpeechRecognition?: new () => unknown })
          .SpeechRecognition ??
        (window as unknown as { webkitSpeechRecognition?: new () => unknown }).webkitSpeechRecognition
      : undefined;

  const sessionsQuery = useAskAiSessions(projectId);
  const sessionDetail = useAskAiSession(projectId, sessionId);
  const chat = useAskAiChat(projectId);

  const stored = sessionDetail.data?.messages ?? [];
  const turns: Turn[] = stored.map((m) => ({
    role: m.role,
    content: m.content,
    response: m.role === 'assistant' ? m.payload : undefined,
  }));
  for (const { user, response } of recent) {
    if (response && stored.some((m) => m.message_id === response.message_id)) continue;
    turns.push({ role: 'user', content: user });
    if (response) turns.push({ role: 'assistant', content: response.answer_markdown, response });
  }

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [turns.length, chat.isPending]);

  const readFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setAttachError(null);
    const next: AskAiAttachment[] = [...attachments];
    for (const file of Array.from(files)) {
      if (next.length >= 3) {
        setAttachError('Up to 3 attachments per message.');
        break;
      }
      if (file.size > 256 * 1024) {
        setAttachError(`${file.name} exceeds the 256 KB text attachment limit.`);
        continue;
      }
      const text = (await file.text()).slice(0, 12000).trim();
      if (!text) continue;
      next.push({ name: file.name, mime_type: file.type || 'text/plain', content_text: text });
    }
    setAttachments(next);
  };

  const onFilePick = (e: ChangeEvent<HTMLInputElement>) => {
    void readFiles(e.target.files);
    e.target.value = '';
  };

  const onDrop = (e: DragEvent<HTMLFormElement>) => {
    e.preventDefault();
    void readFiles(e.dataTransfer.files);
  };

  // Closing the chat must release the microphone.
  useEffect(() => () => speechRef.current?.stop(), []);

  const toggleVoice = () => {
    if (!speechCtor) return;
    if (listening) {
      speechRef.current?.stop();
      setListening(false);
      return;
    }
    const rec = new speechCtor() as {
      lang: string;
      interimResults: boolean;
      onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
      onerror: (() => void) | null;
      onend: (() => void) | null;
      start: () => void;
      stop: () => void;
    };
    rec.lang = 'en-US';
    rec.interimResults = false;
    rec.onresult = (ev) => {
      const chunk = ev.results?.[0]?.[0]?.transcript?.trim();
      if (chunk) setInput((prev) => (prev ? `${prev} ${chunk}` : chunk));
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    speechRef.current = rec;
    setListening(true);
    rec.start();
  };

  const send = (text: string, action?: AgentAction) => {
    const message = text.trim();
    if (!message || chat.isPending) return;
    const files = action ? [] : attachments;
    if (!action) {
      setInput('');
      setAttachments([]);
      setAttachError(null);
    }
    const user = files.length ? `${message}\n[Attached: ${files.map((a) => a.name).join(', ')}]` : message;
    // A message that got an error instead of an answer is replaced by the next try.
    setRecent((all) => [...all.filter((x) => x.response), { user }]);
    chat.mutate(
      {
        message,
        action,
        page_path: pathname,
        session_id: sessionId,
        simple_mode: simpleMode,
        active_artifact_id: activeArtifact?.artifact_id ?? null,
        attachments: files.length ? files : undefined,
      },
      {
        onSuccess: (res) => {
          setSession(projectId, res.session_id);
          setRecent((all) => all.map((x, i) => (i === all.length - 1 ? { ...x, response: res } : x)));
          if (res.artifact) onArtifact(res.artifact);
        },
      },
    );
  };

  // Continue the step that was waiting for a provider's sign-in page.
  useEffect(() => {
    if (!autoSend || chat.isPending) return;
    const next = takeAutoSend(projectId);
    if (next) send(next.message, next.action);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoSend, projectId]);

  const openSession = (id: string | null) => {
    setSession(projectId, id);
    setRecent([]);
    chat.reset();
  };

  return (
    <div className={cn('flex min-h-0 flex-col bg-surface', className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle px-4 py-2.5">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              openSession(null);
              onNewChat?.();
            }}
            className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" /> New chat
          </button>
          {(sessionsQuery.data?.sessions.length ?? 0) > 0 ? (
            <select
              aria-label="Recent chats"
              value={sessionId ?? ''}
              onChange={(e) => openSession(e.target.value || null)}
              className="max-w-[180px] rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px] text-ink-secondary"
            >
              <option value="">Recent chats</option>
              {sessionsQuery.data!.sessions.map((s) => (
                <option key={s.session_id} value={s.session_id}>
                  {s.title}
                </option>
              ))}
            </select>
          ) : null}
        </div>
        <label className="inline-flex items-center gap-1.5 text-[12px] text-ink-secondary">
          <input type="checkbox" checked={simpleMode} onChange={(e) => setSimpleMode(e.target.checked)} />
          Simple words
        </label>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {turns.length === 0 ? (
          <div className="space-y-4 py-6 text-center">
            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-accent/10 text-accent">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-[16px] font-semibold text-ink-primary">What would you like to do for {projectName}?</h3>
              <p className="mx-auto mt-1 max-w-md text-[13px] text-ink-muted">
                Ask in your own words. I check your audits, your plan and your website first, then give you options to
                choose from.
              </p>
            </div>
            <div className="mx-auto grid max-w-2xl gap-2 sm:grid-cols-2">
              {STARTERS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => send(s)}
                  className="rounded-control border border-line-subtle bg-elevated px-3 py-2.5 text-left text-[13px] text-ink-primary transition hover:border-accent/50"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((t, idx) => {
            const isLast = idx === turns.length - 1 && !chat.isPending;
            if (t.role === 'user') {
              return (
                <div key={idx} className="ml-8 whitespace-pre-wrap rounded-card bg-accent p-3.5 text-[13px] leading-relaxed text-white">
                  {t.content}
                </div>
              );
            }
            const response = t.response ?? {};
            const agentSteps = response.execution_steps ?? [];
            return (
              <div key={idx} className="mr-4 space-y-3 rounded-card border border-line-subtle bg-elevated p-3.5 text-[13px] text-ink-primary">
                {agentSteps.length > 0 ? (
                  <details className="text-[12px] text-ink-muted" open={isLast}>
                    <summary className="cursor-pointer">What I checked</summary>
                    <ul className="mt-1 space-y-0.5">
                      {agentSteps.map((st, i) => (
                        <li key={i} className="flex items-start gap-1.5">
                          {st.status === 'completed' ? (
                            <Check className="mt-0.5 h-3 w-3 shrink-0 text-[var(--status-ok)]" />
                          ) : (
                            <TriangleAlert className="mt-0.5 h-3 w-3 shrink-0 text-[var(--sev-high)]" />
                          )}
                          <span>
                            {st.stage}
                            {st.detail ? `: ${st.detail}` : ''}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
                <ChatText>{t.content}</ChatText>
                {response.agent ? (
                  <AgentOptions prompt={response.agent} projectId={projectId} active={isLast} onSend={send} />
                ) : null}
                {response.artifact ? (
                  <button
                    type="button"
                    onClick={() => onArtifact(response.artifact!)}
                    className="inline-flex items-center gap-1.5 rounded-control bg-accent/10 px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-accent/20"
                  >
                    <LayoutDashboard className="h-3.5 w-3.5" /> Open {response.artifact.title}
                  </button>
                ) : null}
                {(response.simple_terms_glossary?.length ?? 0) > 0 ? (
                  <details className="text-[12px]">
                    <summary className="cursor-pointer font-medium text-ink-secondary">
                      Terms explained simply ({response.simple_terms_glossary!.length})
                    </summary>
                    <ul className="mt-1.5 space-y-1 text-ink-muted">
                      {response.simple_terms_glossary!.map((g) => (
                        <li key={g.term}>
                          <strong className="text-ink-primary">{g.term}:</strong> {g.simple_explanation}
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
                {isLast && (response.follow_up_suggestions?.length ?? 0) > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {response.follow_up_suggestions!.map((f) => (
                      <button
                        key={f}
                        type="button"
                        onClick={() => send(f)}
                        className="rounded-full border border-line-subtle bg-surface px-2.5 py-1 text-[12px] text-ink-secondary hover:border-accent/50 hover:text-ink-primary"
                      >
                        {f}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })
        )}
        {chat.isPending ? (
          <div role="status" className="rounded-card border border-line-subtle bg-elevated p-3 text-[12px] text-ink-muted">
            {chat.variables?.action ? 'Working on it…' : 'Checking your project before I answer. This can take up to a minute…'}
          </div>
        ) : null}
        {chat.error ? <ErrorState error={chat.error} /> : null}
        <div ref={endRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={onDrop}
        className="space-y-2 border-t border-line-subtle p-3"
      >
        {attachments.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {attachments.map((a, idx) => (
              <span key={`${a.name}-${idx}`} className="inline-flex items-center gap-1 rounded-full border border-line-subtle bg-elevated px-2.5 py-0.5 text-[11px] text-ink-secondary">
                <Paperclip className="h-3 w-3" /> {a.name}
                <button
                  type="button"
                  aria-label={`Remove ${a.name}`}
                  onClick={() => setAttachments((prev) => prev.filter((_, i) => i !== idx))}
                  className="hover:text-ink-primary"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        {attachError && <p className="text-[11px] text-rose-500">{attachError}</p>}
        <div className="flex items-end gap-2">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".txt,.md,.csv,.json,.xml,.html"
            onChange={onFilePick}
            className="hidden"
            aria-label="Attach text files"
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            title="Attach .txt, .md, .csv, or .json files (max 3)"
            aria-label="Attach files"
            className="rounded-control border border-line-subtle bg-surface p-2 text-ink-secondary hover:bg-elevated hover:text-ink-primary"
          >
            <Paperclip className="h-4 w-4" />
          </button>
          {speechCtor && (
            <button
              type="button"
              onClick={toggleVoice}
              title={listening ? 'Stop voice dictation' : 'Voice dictation'}
              aria-label={listening ? 'Stop voice dictation' : 'Start voice dictation'}
              className={cn(
                'rounded-control border border-line-subtle p-2',
                listening ? 'bg-rose-600 text-white' : 'bg-surface text-ink-secondary hover:bg-elevated hover:text-ink-primary',
              )}
            >
              {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            </button>
          )}
          <textarea
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                send(input);
              }
            }}
            aria-label="Message Ask AI"
            placeholder="Ask anything, or say what you want done…"
            className="flex-1 resize-none rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px] text-ink-primary focus:border-accent focus:outline-none"
          />
          <button
            type="submit"
            disabled={chat.isPending || !input.trim()}
            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
          >
            <Send className="h-3.5 w-3.5" /> Send
          </button>
        </div>
      </form>
    </div>
  );
}
