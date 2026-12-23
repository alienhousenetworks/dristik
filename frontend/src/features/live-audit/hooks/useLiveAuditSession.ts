import { useEffect, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { subscribeSse } from '@/api/sse';
import type { ExecutionEvent, Severity, VisualCaptureManifest } from '@/api/types';
import { useLiveAuditStore } from '@/stores/liveAuditStore';

export interface LiveFindingRecord {
  finding_id?: string;
  id?: string;
  title: string;
  severity?: Severity;
  pillar?: string;
  category?: string;
  status?: string;
  verification_status?: string;
  epistemic_class?: string;
  provenance_class?: string;
  observed_value?: string | null;
  expected_condition?: string | null;
  why_it_matters?: string | null;
  recommended_solution?: string | null;
  evidence_ids?: string[];
  visual_anchor?: {
    page_hash?: string;
    section_id?: string;
    x?: number;
    y?: number;
    confidence?: number;
  } | null;
}

interface VisualIndexResponse {
  analysis_id: string;
  visual_capture_status: 'completed' | 'partial' | 'unavailable';
  page_count: number;
  pages: Array<{
    page_hash: string;
    capture_id?: string;
    url: string;
    capture_status?: string;
  }>;
}

interface EventsHistoryResponse {
  analysis_id: string;
  events: ExecutionEvent[];
  last_sequence: number;
  has_more: boolean;
}

const EVENT_PAGE = 1000;
/** Bounds memory on very long runs. */
const MAX_EVENT_PAGES = 10;

/** The run's whole event history. One page holds only its oldest events. */
export async function loadEventHistory(analysisId: string): Promise<ExecutionEvent[]> {
  const events: ExecutionEvent[] = [];
  let since = 0;
  for (let page = 0; page < MAX_EVENT_PAGES; page += 1) {
    const res = await api.get<EventsHistoryResponse>(`/analyses/${analysisId}/events`, { limit: EVENT_PAGE, since_sequence: since });
    events.push(...(res.events ?? []));
    if (!res.has_more || !(res.last_sequence > since)) break;
    since = res.last_sequence;
  }
  return events;
}

const TERMINAL = ['completed', 'failed', 'stopped', 'cancelled'];
const isTerminalStatus = (status: string | null | undefined) => TERMINAL.includes(String(status ?? '').toLowerCase());

export function useLiveAuditSession(analysisId: string | undefined) {
  const initAudit = useLiveAuditStore((s) => s.initAudit);
  const ingestBatch = useLiveAuditStore((s) => s.ingestBatch);
  const ingestEvent = useLiveAuditStore((s) => s.ingestEvent);
  const setConnectionStatus = useLiveAuditStore((s) => s.setConnectionStatus);
  const upsertCapturedPage = useLiveAuditStore((s) => s.upsertCapturedPage);

  useEffect(() => {
    if (analysisId) initAudit(analysisId);
  }, [analysisId, initAudit]);

  const statusQuery = useQuery({
    queryKey: ['live-audit', 'status', analysisId],
    queryFn: () =>
      api.get<{
        analysis_id: string;
        website_url?: string;
        status?: string;
        progress_percentage?: number | null;
        current_step?: string | null;
        error?: string | null;
      }>(`/analyses/${analysisId}`),
    enabled: Boolean(analysisId),
    refetchInterval: (q) => (isTerminalStatus(q.state.data?.status) ? false : 8000),
  });

  const eventsQuery = useQuery({
    queryKey: ['live-audit', 'events', analysisId],
    queryFn: () => loadEventHistory(analysisId!),
    enabled: Boolean(analysisId),
  });

  const isTerminal = isTerminalStatus(statusQuery.data?.status);

  // A run that ends while it is being watched: findings, captures and the audit lists changed.
  const queryClient = useQueryClient();
  const watchedRunning = useRef<string | null>(null);
  useEffect(() => {
    if (!analysisId || !statusQuery.data) return;
    if (!isTerminal) {
      watchedRunning.current = analysisId;
    } else if (watchedRunning.current === analysisId) {
      watchedRunning.current = null;
      void queryClient.invalidateQueries({ queryKey: ['live-audit', 'findings', analysisId] });
      void queryClient.invalidateQueries({ queryKey: ['live-audit', 'visuals', analysisId] });
      void queryClient.invalidateQueries({ queryKey: ['analyses'] });
    }
  }, [analysisId, isTerminal, statusQuery.data, queryClient]);

  const visualsQuery = useQuery({
    queryKey: ['live-audit', 'visuals', analysisId],
    queryFn: () => api.get<VisualIndexResponse>(`/analyses/${analysisId}/visuals`),
    enabled: Boolean(analysisId),
    refetchInterval: isTerminal ? false : 10_000,
  });

  const findingsQuery = useQuery({
    queryKey: ['live-audit', 'findings', analysisId],
    queryFn: () => api.get<LiveFindingRecord[]>(`/analyses/${analysisId}/findings`),
    enabled: Boolean(analysisId),
    retry: false,
  });

  useEffect(() => {
    if (eventsQuery.data?.length) ingestBatch(eventsQuery.data);
  }, [eventsQuery.data, ingestBatch]);

  // Fetch capture manifests for discovered pages
  useEffect(() => {
    if (!analysisId || !visualsQuery.data?.pages?.length) return;
    let cancelled = false;
    for (const p of visualsQuery.data.pages) {
      if (!p.capture_id) continue;
      void api
        .get<VisualCaptureManifest>(`/analyses/${analysisId}/visuals/${p.page_hash}/${p.capture_id}`)
        .then((manifest) => {
          if (!cancelled) upsertCapturedPage(manifest);
        })
        .catch(() => {
          // Handled per-page in WebsiteInspector
        });
    }
    return () => {
      cancelled = true;
    };
  }, [analysisId, visualsQuery.data, upsertCapturedPage]);

  // Subscribe to SSE with Last-Event-ID replay
  useEffect(() => {
    if (!analysisId || isTerminal) return;
    const unsubscribe = subscribeSse({
      path: `/analyses/${analysisId}/stream`,
      lastSequence: useLiveAuditStore.getState().lastSequence,
      onStatusChange: setConnectionStatus,
      onEvent: (raw) => {
        if (raw && typeof raw === 'object' && 'event_id' in raw) {
          ingestEvent(raw as ExecutionEvent);
        }
      },
    });
    return unsubscribe;
  }, [analysisId, isTerminal, ingestEvent, setConnectionStatus]);

  return {
    statusQuery,
    eventsQuery,
    visualsQuery,
    findingsQuery,
  };
}
