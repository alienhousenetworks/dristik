import { useEffect } from 'react';
import { isRouteErrorResponse, useRouteError } from 'react-router-dom';
import { reportError } from '@/lib/errorReporting';
import { CrashScreen } from './AppErrorBoundary';

/** errorElement for routes: React Router catches render and loader errors here, before any boundary above it. */
export function RouteErrorPage() {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;
  useEffect(() => {
    if (!notFound) reportError(error, 'route');
  }, [error, notFound]);
  if (notFound) {
    return (
      <div role="alert" className="mx-auto mt-24 max-w-md text-center text-[13px]">
        <h1 className="text-[16px] font-semibold text-ink-primary">Page not found</h1>
        <a href="/" className="mt-3 inline-block text-accent">Go to the dashboard</a>
      </div>
    );
  }
  return <CrashScreen />;
}
