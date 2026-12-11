import { Download, FileText } from 'lucide-react';
import { API_BASE } from '@/api/client';

export type ReportModule = 'ai_visibility' | 'regional' | 'sources' | 'perception' | 'brand_vault' | 'journeys' | 'shopping' | 'agent_pages' | 'crawler_telemetry'
  | 'readiness' | 'ai_files' | 'geo_studio' | 'attribution' | 'backlinks';

const LABEL: Record<ReportModule, string> = {
  ai_visibility: 'AI visibility', regional: 'regional visibility', sources: 'citation sources', perception: 'perception',
  brand_vault: 'brand vault', journeys: 'conversations', shopping: 'AI shopping', agent_pages: 'Agent Pages', crawler_telemetry: 'AI crawler telemetry',
  readiness: 'AI readiness', ai_files: 'AI files', geo_studio: 'GEO content & outreach', attribution: 'revenue attribution', backlinks: 'backlinks',
};

/** Download (or open) the standalone PDF report for one workspace module. No audit is needed. */
export function ModuleReportButton({ pid, module }: { pid: string; module: ReportModule }) {
  const base = `${API_BASE}/projects/${pid}/reports/modules/${module}`;
  return (
    <div className="flex items-center gap-1">
      <a href={`${base}?format=pdf&download=true`} download
        className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
        aria-label={`Download ${LABEL[module]} report as PDF`}>
        <Download className="h-3.5 w-3.5" aria-hidden />Download PDF
      </a>
      <a href={`${base}?format=pdf`} target="_blank" rel="noreferrer"
        className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
        aria-label={`Open ${LABEL[module]} report in a new tab`}>
        <FileText className="h-3.5 w-3.5" aria-hidden />Open
      </a>
    </div>
  );
}
