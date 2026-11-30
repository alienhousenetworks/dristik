import type { IntegrationStatus } from '@/api/integrations';

type Tone = 'good' | 'info' | 'warn' | 'bad' | 'muted';

export const STATUS_META: Record<IntegrationStatus, { label: string; tone: Tone; help: string }> = {
  OPERATIONAL: { label: 'Operational', tone: 'good', help: 'Verified and data has synced successfully.' },
  VERIFIED: { label: 'Verified', tone: 'good', help: 'A live request to the provider succeeded.' },
  SYNCING: { label: 'Syncing', tone: 'info', help: 'Data synchronization is running.' },
  CONNECTED: { label: 'Connected, not verified', tone: 'info', help: 'Authorized, but no live provider request has been checked yet. Run Test.' },
  DEGRADED: { label: 'Degraded', tone: 'warn', help: 'Partially working.' },
  RATE_LIMITED: { label: 'Rate limited', tone: 'warn', help: 'The provider is rate limiting requests. Try again later.' },
  EXPIRED: { label: 'Expired', tone: 'bad', help: 'Authorization expired. Reconnect.' },
  REVOKED: { label: 'Revoked', tone: 'bad', help: 'Authorization was revoked at the provider.' },
  FAILED: { label: 'Failed', tone: 'bad', help: 'The provider rejected the credentials or could not be reached.' },
  NOT_CONNECTED: { label: 'Not connected', tone: 'muted', help: 'Available to connect.' },
  NOT_CONFIGURED: { label: 'Not available', tone: 'muted', help: 'This deployment has not configured this provider.' },
  DISABLED: { label: 'Disabled', tone: 'muted', help: 'Intentionally disabled.' },
  REQUIRES_IMPLEMENTATION: { label: 'Coming soon', tone: 'muted', help: 'The backend adapter is not implemented yet.' },
  UNMEASURED: { label: 'Unmeasured', tone: 'muted', help: 'Required evidence is unavailable.' },
};

const TONE_CLASS: Record<Tone, string> = {
  good: 'bg-[var(--sev-low-bg,#e7f6ec)] text-[var(--sev-low,#1b7a3d)]',
  info: 'bg-accent-soft text-accent',
  warn: 'bg-[var(--sev-medium-bg,#fff4e0)] text-[var(--sev-medium,#9a5b00)]',
  bad: 'bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]',
  muted: 'bg-elevated text-ink-secondary',
};

export function StatusBadge({ status }: { status: IntegrationStatus }) {
  const meta = STATUS_META[status] ?? { label: status, tone: 'muted' as Tone, help: '' };
  return (
    <span
      title={meta.help}
      data-status={status}
      className={`inline-flex items-center whitespace-nowrap rounded px-2 py-0.5 text-[11px] font-medium ${TONE_CLASS[meta.tone]}`}
    >
      {meta.label}
    </span>
  );
}
