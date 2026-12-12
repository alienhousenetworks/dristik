import { useEffect, useRef, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Loader2, Play, Square } from 'lucide-react';
import { ErrorState } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { initialBody, initialParams, type WorkContext } from './context';
import { executeOperation, type ParamValues } from './execute';
import { BodyFields, missingRequired, ParamFields } from './SchemaForm';
import { ResultView } from './ResultView';
import type { ExecutionResult, Operation } from './types';

export const METHOD_STYLE: Record<Operation['method'], string> = {
  GET: 'border-[var(--status-success,#16a34a)]/40 text-[var(--status-success,#16a34a)]',
  POST: 'border-accent/40 text-accent',
  PUT: 'border-[var(--sev-high)]/40 text-[var(--sev-high)]',
  PATCH: 'border-[var(--sev-high)]/40 text-[var(--sev-high)]',
  DELETE: 'border-[var(--sev-critical)]/40 text-[var(--sev-critical)]',
};

export function MethodBadge({ method }: { method: Operation['method'] }) {
  return (
    <span className={cn('inline-block w-14 shrink-0 rounded border px-1 py-0.5 text-center font-mono text-[10px] font-semibold', METHOD_STYLE[method])}>
      {method}
    </span>
  );
}

function ConfirmDialog({
  op,
  open,
  onOpenChange,
  onConfirm,
}: {
  op: Operation;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/30" />
        <Dialog.Content className="fixed left-1/2 top-[22%] z-50 w-[92vw] max-w-md -translate-x-1/2 rounded-card border border-line-subtle bg-surface p-5 shadow-[var(--shadow-popover)]">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[var(--sev-critical)]" />
            <div className="space-y-2">
              <Dialog.Title className="text-[15px] font-semibold text-ink-primary">Run “{op.summary}”?</Dialog.Title>
              <Dialog.Description className="text-[13px] text-ink-secondary">
                This changes or removes data, or acts outside Dristik, and may not be reversible.
              </Dialog.Description>
              <code className="block break-all rounded-control bg-elevated px-2 py-1 font-mono text-[11px] text-ink-secondary">
                {op.method} {op.path}
              </code>
            </div>
          </div>
          <div className="mt-5 flex justify-end gap-2">
            <Dialog.Close asChild>
              <button type="button" className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-secondary hover:bg-elevated">
                Cancel
              </button>
            </Dialog.Close>
            <button
              type="button"
              onClick={() => {
                onOpenChange(false);
                onConfirm();
              }}
              className="rounded-control bg-[var(--sev-critical)] px-3 py-1.5 text-[13px] font-medium text-white hover:opacity-90"
            >
              Yes, run it
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** Inputs, run and result for one backend operation. */
export function OperationPanel({ op, ctx }: { op: Operation; ctx: WorkContext }) {
  const qc = useQueryClient();
  const [values, setValues] = useState<ParamValues>(() => initialParams(op, ctx));
  const [body, setBody] = useState<unknown>(() => initialBody(op.body, op, ctx));
  const [bodyError, setBodyError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  const run = useMutation<ExecutionResult, unknown, void>({
    mutationFn: () => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      return executeOperation(op, values, body, controller.signal);
    },
    onSuccess: () => {
      if (op.method !== 'GET') void qc.invalidateQueries({ queryKey: ['explore', 'options'] });
    },
  });

  const missing = missingRequired(op, values, body);
  const blocked = missing.length > 0 || Boolean(bodyError);
  const verb = op.method === 'GET' ? 'Load' : 'Run';
  const aborted = run.error instanceof DOMException && run.error.name === 'AbortError';

  return (
    <section aria-label={op.summary} className="space-y-4">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <MethodBadge method={op.method} />
          <h2 className="text-[16px] font-semibold text-ink-primary">{op.summary}</h2>
          {op.danger ? (
            <span className="rounded border border-[var(--sev-critical)]/40 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-[var(--sev-critical)]">
              Changes data
            </span>
          ) : null}
        </div>
        <code className="block break-all font-mono text-[11px] text-ink-muted">/api/v1{op.path}</code>
        {op.description ? <p className="whitespace-pre-line text-[13px] leading-relaxed text-ink-secondary">{op.description}</p> : null}
      </header>

      <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-4">
        <ParamFields op={op} ctx={ctx} values={values} onChange={setValues} />
        {op.body ? <BodyFields schema={op.body} value={body} onChange={setBody} onError={setBodyError} /> : null}
        {!op.params.length && !op.body ? <p className="text-[12px] text-ink-muted">No inputs needed.</p> : null}

        <div className="flex flex-wrap items-center gap-3 border-t border-line-subtle pt-3">
          {run.isPending ? (
            <button
              type="button"
              onClick={() => abortRef.current?.abort()}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-secondary hover:bg-elevated"
            >
              <Square className="h-3.5 w-3.5" /> Cancel
            </button>
          ) : (
            <button
              type="button"
              disabled={blocked}
              onClick={() => (op.danger ? setConfirming(true) : run.mutate())}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-control px-3.5 py-1.5 text-[13px] font-medium text-white disabled:cursor-not-allowed disabled:opacity-50',
                op.danger ? 'bg-[var(--sev-critical)] hover:opacity-90' : 'bg-accent hover:bg-accent-hover',
              )}
            >
              <Play className="h-3.5 w-3.5" /> {verb}
            </button>
          )}
          {run.isPending ? (
            <span className="inline-flex items-center gap-1.5 text-[12px] text-ink-muted">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Working…
            </span>
          ) : null}
          {missing.length ? <span className="text-[12px] text-ink-muted">Needed: {missing.join(', ')}</span> : null}
          {bodyError ? <span className="text-[12px] text-[var(--sev-critical)]">{bodyError}</span> : null}
        </div>
      </div>

      {run.isError && !aborted ? <ErrorState error={run.error} onRetry={() => run.mutate()} /> : null}
      {aborted ? <p className="text-[12px] text-ink-muted">Cancelled.</p> : null}
      {run.isSuccess ? (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-ink-muted">
            <span>HTTP {run.data.status}</span>
            <span>{run.data.durationMs} ms</span>
            {run.data.requestId ? <span>request_id: {run.data.requestId}</span> : null}
          </div>
          <ResultView data={run.data.data} filename={`${op.id.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '').toLowerCase()}.json`} />
        </div>
      ) : null}

      <ConfirmDialog op={op} open={confirming} onOpenChange={setConfirming} onConfirm={() => run.mutate()} />
    </section>
  );
}
