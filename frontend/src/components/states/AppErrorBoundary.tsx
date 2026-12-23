import { Component, type ErrorInfo, type ReactNode } from 'react';
import { reportError } from '@/lib/errorReporting';

export function CrashScreen({ onReload }: { onReload?: () => void }) {
  return (
    <div role="alert" className="mx-auto mt-24 max-w-md rounded-card border border-line-subtle bg-surface p-6 text-center text-[13px]">
      <h1 className="text-[16px] font-semibold text-ink-primary">Something went wrong on this page</h1>
      <p className="mt-2 text-ink-secondary">The error was reported to us. Reloading usually fixes it; your data is safe.</p>
      <button
        type="button"
        onClick={onReload ?? (() => window.location.reload())}
        className="mt-4 rounded-control bg-accent px-4 py-1.5 font-medium text-white hover:bg-accent-hover"
      >
        Reload
      </button>
    </div>
  );
}

/** Last line of defence for render crashes outside the router (providers, shell). */
export class AppErrorBoundary extends Component<{ children: ReactNode }, { crashed: boolean }> {
  state = { crashed: false };

  static getDerivedStateFromError() {
    return { crashed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    reportError(error, 'render', { component_stack: info.componentStack?.slice(0, 4000) ?? undefined });
  }

  render() {
    return this.state.crashed ? <CrashScreen /> : this.props.children;
  }
}
