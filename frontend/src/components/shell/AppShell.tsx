import { useState } from 'react';
import { Outlet } from 'react-router-dom';
import { api } from '@/api/client';
import type { UserIdentity } from '@/api/types';
import { AskAiPanel } from '@/features/ask-ai/AskAiPanel';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';
import { ContextBar } from './ContextBar';
import { CommandPalette } from './CommandPalette';

export function AppShell({
  user,
  onLogout,
}: {
  user: UserIdentity | null;
  onLogout: () => void;
}) {
  const isStaff = Boolean(user?.is_staff || user?.is_system_admin || user?.role === 'system_admin');
  const [resendMsg, setResendMsg] = useState<string | null>(null);
  const [resending, setResending] = useState(false);

  const resendVerification = async () => {
    setResending(true);
    try {
      const res = await api.post<{ delivery_status?: string }>('/auth/resend-verification');
      setResendMsg(
        res.delivery_status === 'sent'
          ? 'Verification link sent. Check your inbox.'
          : 'Verification email transport is not configured on this instance.',
      );
    } catch {
      setResendMsg('Could not resend verification email. Try again shortly.');
    } finally {
      setResending(false);
    }
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-canvas text-ink-primary">
      <Sidebar isStaff={isStaff} />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <TopBar user={user} onLogout={onLogout} />
        <ContextBar />
        {user && user.email_verified === false ? (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated px-4 py-2 text-[12px] text-ink-secondary lg:px-8"
          >
            <span>
              Verify your email address (<strong>{user.email}</strong>) to secure your account.
              {resendMsg ? <span className="ml-2 text-ink-primary">{resendMsg}</span> : null}
            </span>
            <button
              type="button"
              disabled={resending}
              onClick={() => void resendVerification()}
              className="font-medium text-accent hover:underline disabled:opacity-50"
            >
              {resending ? 'Sending…' : 'Resend verification email'}
            </button>
          </div>
        ) : null}
        <main className="flex-1 overflow-y-auto px-4 py-6 lg:px-8">
          <div className="mx-auto w-full max-w-workspace">
            <Outlet />
          </div>
        </main>
      </div>
      <AskAiPanel />
      <CommandPalette isStaff={isStaff} />
    </div>
  );
}
