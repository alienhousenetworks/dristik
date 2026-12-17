import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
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
    refetchInterval: (q) => {
      const st = String(q.state.data?.status ?? '').toLowerCase();
      return st === 'completed' || st === 'failed' || st === 'stopped' ? false : 8000;
    },
  });

  const eventsQuery = useQuery({
    queryKey: ['live-audit', 'events', analysisId],
    queryFn: () => api.get<EventsHistoryResponse>(`/analyses/${analysisId}/events`, { limit: 500 }),
    enabled: Boolean(analysisId),
  });

  const isTerminal = ['completed', 'failed', 'stopped'].includes(
    String(statusQuery.data?.status ?? '').toLowerCase(),
  );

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
    if (eventsQuery.data?.events?.length) {
      ingestBatch(eventsQuery.data.events);
    }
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
