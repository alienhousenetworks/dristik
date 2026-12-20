import { Outlet } from 'react-router-dom';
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

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-canvas text-ink-primary">
      <Sidebar isStaff={isStaff} />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <TopBar user={user} onLogout={onLogout} />
        <ContextBar />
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
