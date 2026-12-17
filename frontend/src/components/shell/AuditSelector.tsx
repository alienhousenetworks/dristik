import { useLocation } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { toLogicalPath } from '@/app/projectScope';
import { formatAuditOptionLabel } from '@/lib/exactReason';
import { useActiveAudit } from '@/lib/useActiveAudit';

/**
 * Global Audit-ID selector mounted in the application shell.
 * Switching audits updates the persisted uiStore context and keeps :id / ?audit= routes in sync.
 */
export function AuditSelector() {
  const location = useLocation();
  const { search } = location;
  // Match on the path inside the project (/p/:id/audits/x -> /audits/x); navigate() re-scopes it.
  const pathname = toLogicalPath(location.pathname);
  const navigate = useNavigate();
  const { auditId, analyses, isLoading, setActiveAuditId } = useActiveAudit(null, 50);

  const handleChange = (nextId: string) => {
    if (!nextId) return;
    setActiveAuditId(nextId);

    // If the user is currently viewing an :id-parameterized audit/report/execution route, navigate to the new audit's view.
    const reportMatch = pathname.match(/^\/reports\/(?!catalog$|generate$)([^/]+)$/);
    if (reportMatch) {
      navigate(`/reports/${nextId}`, { replace: true });
      return;
    }
    const auditDetailMatch = pathname.match(/^\/audits\/(?!new$|quick-scan$|running$|scheduled$|compare$|templates$|history$)([^/]+)$/);
    if (auditDetailMatch) {
      navigate(`/audits/${nextId}`, { replace: true });
      return;
    }
    if (/^\/audits\/[^/]+\/overview$/.test(pathname)) {
      navigate(`/audits/${nextId}/overview`, { replace: true });
      return;
    }
    if (/^\/execution\/[^/]+\/canvas$/.test(pathname)) {
      navigate(`/execution/${nextId}/canvas`, { replace: true });
      return;
    }
    const execMatch = pathname.match(/^\/execution\/([^/]+)$/);
    if (execMatch) {
      navigate(`/execution/${nextId}`, { replace: true });
      return;
    }

    if (search.includes('audit=')) {
      const sp = new URLSearchParams(search);
      sp.set('audit', nextId);
      navigate(`${pathname}?${sp.toString()}`, { replace: true });
    }
  };

  if (isLoading) {
    return (
      <span className="font-mono text-[11px] text-ink-muted">Loading audits…</span>
    );
  }

  if (analyses.length === 0) {
    return (
      <span className="font-mono text-[11px] text-ink-muted">No audits yet</span>
    );
  }

  return (
    <select
      aria-label="Active workspace audit"
      value={auditId ?? ''}
      onChange={(e) => handleChange(e.target.value)}
      className="max-w-[360px] truncate rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[11px] font-medium text-ink-primary hover:border-line-strong focus:border-accent focus:outline-none"
    >
      {analyses.map((a) => (
        <option key={a.analysis_id} value={a.analysis_id}>
          {formatAuditOptionLabel(a)}
        </option>
      ))}
    </select>
  );
}
