import { useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import {
  Bot,
  FolderKanban,
  LayoutDashboard,
  MessageSquarePlus,
  Mic,
  MicOff,
  Paperclip,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  type ArtifactSpec,
  type AskAiAttachment,
  type AskAiChatResponse,
  useAskAiArtifacts,
  useAskAiChat,
  useAskAiSession,
  useAskAiSessions,
  useDeleteAskAiArtifact,
  useRefreshAskAiArtifact,
  useSaveAskAiArtifact,
} from './api';
import { DynamicArtifactCanvas } from './DynamicArtifactCanvas';
import { AgentDelegationPanel, OperationsAndMonitoringPanel } from './AskAiOpsPanels';

const STARTERS = [
  'Explain our latest audit in simple terms',
  'Create an executive KPI, analytics & summary dashboard',
  "What's working well vs. what's failing right now?",
  'Build a 30/60/90-day remediation plan for our top risks',
];

type Mode = 'workspace' | 'artifacts' | 'agents' | 'operations';

export function AskAiPage() {
  const { project, isLoading: projectLoading } = useActiveProject();
  const pid = project?.project_id ?? null;

  const [mode, setMode] = useState<Mode>('workspace');
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [simpleMode, setSimpleMode] = useState(true);
  const [activeArtifact, setActiveArtifact] = useState<ArtifactSpec | null>(null);
  const [expandedCanvas, setExpandedCanvas] = useState(false);
  const [localTurns, setLocalTurns] = useState<
    { role: 'user' | 'assistant'; content: string; response?: AskAiChatResponse }[]
  >([]);
  const [attachments, setAttachments] = useState<AskAiAttachment[]>([]);
  const [attachError, setAttachError] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const speechRef = useRef<{ stop: () => void } | null>(null);

  const speechCtor =
    typeof window !== 'undefined'
      ? (window as unknown as { SpeechRecognition?: new () => unknown; webkitSpeechRecognition?: new () => unknown })
          .SpeechRecognition ??
        (window as unknown as { webkitSpeechRecognition?: new () => unknown }).webkitSpeechRecognition
      : undefined;

  const sessionsQuery = useAskAiSessions(pid);
  const sessionDetail = useAskAiSession(pid, sessionId);
  const artifactsQuery = useAskAiArtifacts(pid);

  const chat = useAskAiChat(pid ?? '');
  const saveArtifact = useSaveAskAiArtifact(pid ?? '');
  const refreshArtifact = useRefreshAskAiArtifact(pid ?? '');
  const deleteArtifact = useDeleteAskAiArtifact(pid ?? '');

  if (projectLoading) return <LoadingSkeleton rows={6} />;
  if (!project || !pid) {
    return (
      <EmptyState
        title="Select a project to use Ask AI"
        description="Ask AI analyzes your active project's audits, findings, trends, and connected data."
      />
    );
  }

  const storedMessages = sessionDetail.data?.messages ?? [];
  const turns = sessionId && storedMessages.length > 0
    ? storedMessages.map((m) => ({
        role: m.role,
        content: m.content,
        response: m.role === 'assistant' ? (m.payload as AskAiChatResponse) : undefined,
      }))
    : localTurns;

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

  const sendPrompt = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || chat.isPending) return;
    const filesToSend = attachments;
    setInput('');
    setAttachments([]);
    setAttachError(null);
    const label = filesToSend.length ? `${trimmed}\n[Attached: ${filesToSend.map((a) => a.name).join(', ')}]` : trimmed;
    setLocalTurns((prev) => [...prev, { role: 'user', content: label }]);
    chat.mutate(
      {
        message: trimmed,
        session_id: sessionId,
        simple_mode: simpleMode,
        active_artifact_id: activeArtifact?.artifact_id ?? null,
        attachments: filesToSend.length ? filesToSend : undefined,
      },
      {
        onSuccess: (res) => {
          setSessionId(res.session_id);
          setLocalTurns((prev) => [...prev, { role: 'assistant', content: res.answer_markdown, response: res }]);
          if (res.artifact) {
            setActiveArtifact(res.artifact);
          }
        },
      },
    );
  };

  const handleSave = () => {
    if (!activeArtifact) return;
    saveArtifact.mutate(
      { title: activeArtifact.title, spec: activeArtifact },
      {
        onSuccess: (saved) => setActiveArtifact(saved.spec),
      },
    );
  };

  const handleRefresh = () => {
    if (!activeArtifact?.artifact_id) return;
    refreshArtifact.mutate(activeArtifact.artifact_id, {
      onSuccess: (saved) => setActiveArtifact(saved.spec),
    });
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Ask AI"
        description={`Project-aware intelligence & interactive dashboard studio for ${project.name} (${project.primary_domain}).`}
        actions={
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ['workspace', 'Workspace', Sparkles],
                ['artifacts', `Saved Artifacts (${artifactsQuery.data?.artifacts.length ?? 0})`, LayoutDashboard],
                ['agents', 'Specialist Agents', Bot],
                ['operations', 'Ops & Monitoring', ShieldCheck],
              ] as const
            ).map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                onClick={() => setMode(id)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-control px-3 py-1.5 text-[12px] font-medium transition',
                  mode === id
                    ? 'bg-accent text-white'
                    : 'border border-line-subtle text-ink-secondary hover:bg-elevated',
                )}
              >
                <Icon className="h-3.5 w-3.5" /> {label}
              </button>
            ))}
          </div>
        }
      />

      {mode === 'workspace' ? (
        <div className={cn('grid gap-4', expandedCanvas && activeArtifact ? 'grid-cols-1' : 'lg:grid-cols-12')}>
          {/* Left Pane: Chat */}
          {!(expandedCanvas && activeArtifact) ? (
            <div className={cn('flex flex-col rounded-card border border-line-subtle bg-surface', activeArtifact ? 'lg:col-span-5' : 'lg:col-span-12')}>
              {/* Chat Toolbar */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle px-4 py-2.5">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setSessionId(null);
                      setLocalTurns([]);
                      setActiveArtifact(null);
                    }}
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
                  >
                    <MessageSquarePlus className="h-3.5 w-3.5" /> New chat
                  </button>
                  {(sessionsQuery.data?.sessions.length ?? 0) > 0 ? (
                    <select
                      aria-label="Recent sessions"
                      value={sessionId ?? ''}
                      onChange={(e) => {
                        setSessionId(e.target.value || null);
                        setLocalTurns([]);
                      }}
                      className="max-w-[200px] rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px] text-ink-secondary"
                    >
                      <option value="">Current session</option>
                      {sessionsQuery.data!.sessions.map((s) => (
                        <option key={s.session_id} value={s.session_id}>
                          {s.title}
                        </option>
                      ))}
                    </select>
                  ) : null}
                </div>
                <label className="inline-flex items-center gap-1.5 text-[12px] text-ink-secondary">
                  <input
                    type="checkbox"
                    checked={simpleMode}
                    onChange={(e) => setSimpleMode(e.target.checked)}
                  />
                  Explain in simple terms
                </label>
              </div>

              {/* Messages */}
              <div className="max-h-[580px] flex-1 space-y-4 overflow-y-auto p-4">
                {turns.length === 0 ? (
                  <div className="space-y-4 py-6 text-center">
                    <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-accent/10 text-accent">
                      <Sparkles className="h-5 w-5" />
                    </div>
                    <div>
                      <h3 className="text-[15px] font-semibold text-ink-primary">
                        What would you like to understand or build?
                      </h3>
                      <p className="mt-1 text-[12px] text-ink-muted">
                        Ask questions in plain English or instruct Ask AI to generate an interactive KPI, analytics &amp; summary dashboard from your real project data.
                      </p>
                    </div>
                    <div className="mx-auto grid max-w-2xl gap-2 sm:grid-cols-2">
                      {STARTERS.map((s) => (
                        <button
                          key={s}
                          type="button"
                          onClick={() => sendPrompt(s)}
                          className="rounded-control border border-line-subtle bg-elevated px-3 py-2.5 text-left text-[12px] text-ink-primary transition hover:border-accent/50"
                        >
                          {s}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  turns.map((t, idx) => (
                    <div
                      key={idx}
                      className={cn(
                        'rounded-card p-3.5 text-[13px]',
                        t.role === 'user'
                          ? 'ml-8 bg-accent text-white'
                          : 'mr-4 border border-line-subtle bg-elevated text-ink-primary',
                      )}
                    >
                      <div className="whitespace-pre-wrap leading-relaxed">{t.content}</div>
                      {t.role === 'assistant' && t.response ? (
                        <div className="mt-3 space-y-2 border-t border-line-subtle pt-2.5">
                          {t.response.artifact ? (
                            <button
                              type="button"
                              onClick={() => setActiveArtifact(t.response!.artifact!)}
                              className="inline-flex items-center gap-1.5 rounded-control bg-accent/10 px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-accent/20"
                            >
                              <LayoutDashboard className="h-3.5 w-3.5" /> Open {t.response.artifact.title}
                            </button>
                          ) : null}
                          {(t.response.simple_terms_glossary?.length ?? 0) > 0 ? (
                            <details className="text-[12px]">
                              <summary className="cursor-pointer font-medium text-ink-secondary">
                                Terms explained simply ({t.response.simple_terms_glossary.length})
                              </summary>
                              <ul className="mt-1.5 space-y-1 text-ink-muted">
                                {t.response.simple_terms_glossary.map((g) => (
                                  <li key={g.term}>
                                    <strong className="text-ink-primary">{g.term}:</strong> {g.simple_explanation}
                                  </li>
                                ))}
                              </ul>
                            </details>
                          ) : null}
                          {(t.response.execution_steps?.length ?? 0) > 0 ? (
                            <details className="text-[11px] text-ink-muted">
                              <summary className="cursor-pointer">
                                Harness trace ({t.response.mode} · {t.response.execution_steps.length} steps)
                              </summary>
                              <ul className="mt-1 space-y-0.5">
                                {t.response.execution_steps.map((st, sIdx) => (
                                  <li key={sIdx}>
                                    • {st.stage} [{st.status}] — {st.detail} ({st.duration_ms}ms)
                                  </li>
                                ))}
                              </ul>
                            </details>
                          ) : null}
                          {(t.response.follow_up_suggestions?.length ?? 0) > 0 ? (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {t.response.follow_up_suggestions.map((f) => (
                                <button
                                  key={f}
                                  type="button"
                                  onClick={() => sendPrompt(f)}
                                  className="rounded-full border border-line-subtle bg-surface px-2.5 py-1 text-[11px] text-ink-secondary hover:border-accent/50 hover:text-ink-primary"
                                >
                                  {f}
                                </button>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  ))
                )}
                {chat.isPending ? (
                  <div className="rounded-card border border-line-subtle bg-elevated p-3 text-[12px] text-ink-muted">
                    Analyzing verified project data and building response…
                  </div>
                ) : null}
                {chat.error ? <ErrorState error={chat.error} /> : null}
              </div>

              {/* Prompt Input (multiline, file attachments, voice dictation) */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  sendPrompt(input);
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
                        sendPrompt(input);
                      }
                    }}
                    placeholder="Ask about your audit, drop a CSV/Markdown brief, or say: Create an executive KPI & risk dashboard... (Shift+Enter for newline)"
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
          ) : null}

          {/* Right Pane: Interactive Dashboard / Artifact Canvas */}
          {activeArtifact ? (
            <div className={cn(expandedCanvas ? 'col-span-1' : 'lg:col-span-7')}>
              <DynamicArtifactCanvas
                artifact={activeArtifact}
                onSave={handleSave}
                onRefresh={activeArtifact.artifact_id ? handleRefresh : undefined}
                isSaving={saveArtifact.isPending}
                isRefreshing={refreshArtifact.isPending}
                expanded={expandedCanvas}
                onToggleExpand={() => setExpandedCanvas((v) => !v)}
              />
            </div>
          ) : null}
        </div>
      ) : mode === 'artifacts' ? (
        <div className="space-y-3">
          {artifactsQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : (artifactsQuery.data?.artifacts.length ?? 0) === 0 ? (
            <EmptyState
              title="No saved AI artifacts yet"
              description="Ask AI to create a KPI dashboard, executive report, or 90-day plan, then click Save."
              actionLabel="Back to Ask AI"
              onAction={() => setMode('workspace')}
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {artifactsQuery.data!.artifacts.map((art) => (
                <div key={art.artifact_id} className="flex flex-col justify-between rounded-card border border-line-subtle bg-surface p-4">
                  <div>
                    <div className="flex items-center justify-between text-[11px] text-ink-muted">
                      <span className="uppercase">{art.type} · v{art.version}</span>
                      <span>{new Date(art.updated_at).toLocaleDateString()}</span>
                    </div>
                    <h3 className="mt-1 text-[14px] font-semibold text-ink-primary">{art.title}</h3>
                    <p className="mt-1 line-clamp-2 text-[12px] text-ink-secondary">{art.spec.executive_summary}</p>
                  </div>
                  <div className="mt-3 flex items-center justify-between border-t border-line-subtle pt-2.5">
                    <button
                      type="button"
                      onClick={() => {
                        setActiveArtifact(art.spec);
                        setMode('workspace');
                      }}
                      className="inline-flex items-center gap-1 text-[12px] font-medium text-accent hover:underline"
                    >
                      <FolderKanban className="h-3.5 w-3.5" /> Open in Canvas
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteArtifact.mutate(art.artifact_id)}
                      className="text-ink-muted hover:text-rose-500"
                      title="Delete artifact"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : mode === 'agents' ? (
        <AgentDelegationPanel projectId={pid} />
      ) : (
        <OperationsAndMonitoringPanel projectId={pid} />
      )}
    </div>
  );
}
