import { useState } from 'react';
import { AlertOctagon, Copy, CreditCard, Inbox, Lock, RefreshCw } from 'lucide-react';
import { ApiError } from '@/api/client';
import { cn } from '@/lib/cn';

export function LoadingSkeleton({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn('space-y-3', className)} aria-busy="true" aria-label="Loading content">
      <div className="h-6 w-48 animate-pulse rounded-control bg-elevated" />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="h-28 animate-pulse rounded-card border border-line-subtle bg-surface" />
        ))}
      </div>
      <div className="space-y-2 rounded-card border border-line-subtle bg-surface p-4">
        {Array.from({ length: rows }).map((_, i) => (
          <div key={i} className="h-8 animate-pulse rounded bg-elevated" />
        ))}
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  variant = 'no_data',
  actionLabel,
  onAction,
}: {
  title: string;
  description: string;
  variant?: 'no_data' | 'filtered' | 'not_measured';
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-card border border-line-subtle px-6 py-12 text-center',
        variant === 'not_measured' ? 'surface-hatched' : 'bg-surface',
      )}
    >
      <Inbox className="h-8 w-8 text-ink-muted" strokeWidth={1.5} />
      <h3 className="mt-3 text-[15px] font-semibold text-ink-primary">{title}</h3>
      <p className="mt-1 max-w-md text-[13px] text-ink-secondary">{description}</p>
      {actionLabel && onAction ? (
        <button
          type="button"
          onClick={onAction}
          className="mt-4 rounded-control bg-accent px-3.5 py-2 text-[13px] font-medium text-white transition-colors duration-micro hover:bg-accent-hover"
        >
          {actionLabel}
        </button>
      ) : null}
    </div>
  );
}

export function ErrorState({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const apiErr = error instanceof ApiError ? error : null;
  const message = apiErr?.detail ?? (error instanceof Error ? error.message : 'Unexpected error');

  const diagnostics = JSON.stringify(
    {
      endpoint: apiErr?.endpoint ?? 'unknown',
      status: apiErr?.status ?? null,
      detail: message,
      requestId: apiErr?.requestId ?? null,
      timestamp: new Date().toISOString(),
    },
    null,
    2,
  );

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(diagnostics);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard failure in non-secure contexts
    }
  };

  return (
    <div
      role="alert"
      className="rounded-card border border-[var(--sev-critical)]/30 bg-surface p-5"
    >
      <div className="flex items-start gap-3">
        <AlertOctagon className="mt-0.5 h-5 w-5 shrink-0 text-[var(--sev-critical)]" />
        <div className="min-w-0 flex-1">
          <h3 className="text-[15px] font-semibold text-ink-primary">
            Request failed{apiErr ? ` (HTTP ${apiErr.status})` : ''}
          </h3>
          <p className="mt-1 text-[13px] text-ink-secondary">{message}</p>
          {apiErr ? (
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-ink-muted">
              <span>endpoint: {apiErr.endpoint}</span>
              {apiErr.requestId ? <span>request_id: {apiErr.requestId}</span> : null}
            </div>
          ) : null}
          <div className="mt-4 flex flex-wrap items-center gap-2">
            {onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Retry
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => void handleCopy()}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:border-line-strong"
            >
              <Copy className="h-3.5 w-3.5" />
              {copied ? 'Diagnostics copied' : 'Copy diagnostics'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function PermissionState({
  status,
  reason,
  actionLabel,
  onAction,
}: {
  status: 401 | 402 | 403;
  reason?: string | null;
  actionLabel?: string;
  onAction?: () => void;
}) {
  const meta =
    status === 401
      ? {
          icon: Lock,
          title: 'Sign in required (401)',
          fallback: 'Your session has expired or you are not signed in.',
          defaultAction: 'Sign in',
        }
      : status === 402
        ? {
            icon: CreditCard,
            title: 'Plan or credits required (402)',
            fallback: 'This action requires additional credits or an upgraded tier.',
            defaultAction: 'View billing & credits',
          }
        : {
            icon: Lock,
            title: 'Permission required (403)',
            fallback: 'Your current organisation role does not permit this action.',
            defaultAction: 'Return to workspace',
          };

  const Icon = meta.icon;

  return (
    <div
      role="alert"
      className="flex flex-col items-center justify-center rounded-card border border-line-subtle bg-surface px-6 py-12 text-center"
    >
      <Icon className="h-8 w-8 text-ink-secondary" strokeWidth={1.5} />
      <h3 className="mt-3 text-[16px] font-semibold text-ink-primary">{meta.title}</h3>
      <p className="mt-1 max-w-md text-[13px] text-ink-secondary">{reason || meta.fallback}</p>
      {onAction ? (
        <button
          type="button"
          onClick={onAction}
          className="mt-4 rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
        >
          {actionLabel ?? meta.defaultAction}
        </button>
      ) : null}
    </div>
  );
}
