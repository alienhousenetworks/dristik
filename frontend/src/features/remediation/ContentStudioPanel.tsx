import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, FileText, Rocket, CalendarPlus } from 'lucide-react';
import { api } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { RepurposePanel } from './RepurposePanel';
import { AddContentItem, ScheduleContentItem } from './ContentStudioExtras';

interface ContentItem {
  item_id: string;
  title: string;
  target_query: string;
  target_url?: string | null;
  content_type: string;
  pillar: string;
  status: string;
  draft_markdown?: string | null;
  schema_jsonld?: string | null;
  published_url?: string | null;
  indexnow_status?: string | null;
  scheduled_for?: string | null;
  assignee?: string | null;
  credits_charged?: number;
}

export function ContentStudioPanel({
  auditId,
  integrationId,
}: {
  auditId: string | null;
  integrationId: string;
}) {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const itemsQuery = useQuery({
    queryKey: ['content-studio', auditId],
    queryFn: () => api.get<{ items: ContentItem[] }>(`/content-studio/${auditId}`),
    enabled: Boolean(auditId),
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ['content-studio', auditId] });

  const seedCalendarMutation = useMutation({
    mutationFn: () => api.post(`/content-studio/${auditId}/calendar`),
    onSuccess: () => {
      setBanner('Generated prioritized Content & AEO briefs from audited findings.');
      invalidate();
    },
  });

  const draftMutation = useMutation({
    mutationFn: (itemId: string) => api.post(`/content-studio/items/${itemId}/draft`, {}),
    onSuccess: () => {
      setBanner('Answer-first draft + Article/FAQPage JSON-LD bundle generated.');
      invalidate();
    },
  });

  const approveMutation = useMutation({
    mutationFn: (itemId: string) => api.post(`/content-studio/items/${itemId}/approve`),
    onSuccess: () => {
      setBanner('Draft approved and ready for CMS/GitHub publishing.');
      invalidate();
    },
  });

  const publishMutation = useMutation({
    mutationFn: (itemId: string) =>
      api.post<{ message?: string }>(`/content-studio/items/${itemId}/publish`, {
        integration_id: integrationId,
      }),
    onSuccess: (res) => {
      setBanner(res?.message || 'Published content item and queued T+1/14/30/60d attribution.');
      invalidate();
    },
  });

  if (!auditId) {
    return (
      <EmptyState
        title="Select an audit for Content & AEO Studio"
        description="Generate answer-first articles, FAQ hubs, and JSON-LD bundles directly from audited gaps."
      />
    );
  }
  if (itemsQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (itemsQuery.error) return <ErrorState error={itemsQuery.error} onRetry={() => void itemsQuery.refetch()} />;

  const items = itemsQuery.data?.items ?? [];
  const active = items.find((i) => i.item_id === selectedId) ?? items[0] ?? null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-line-subtle bg-surface px-4 py-3">
        <div>
          <h2 className="text-[14px] font-semibold text-ink-primary">
            Content & Answer-Engine Production Studio
          </h2>
          <p className="text-[11.5px] text-ink-muted">
            Audit Gap → Fact-Grounded Brief → Draft + JSON-LD → Paid Publish (15 cr) → IndexNow & Attribution.
          </p>
        </div>
        <button
          type="button"
          disabled={seedCalendarMutation.isPending}
          onClick={() => seedCalendarMutation.mutate()}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          <CalendarPlus className="h-3.5 w-3.5" />
          {seedCalendarMutation.isPending ? 'Generating…' : 'Generate calendar from audit'}
        </button>
      </div>

      {banner ? (
        <div className="rounded-control border border-[var(--status-ok)]/30 bg-[var(--status-ok)]/10 px-3 py-2 text-[12px] text-ink-primary">
          {banner}
        </div>
      ) : null}

      {publishMutation.error ? <ErrorState error={publishMutation.error} /> : null}

      {auditId ? (
        <AddContentItem
          auditId={auditId}
          onDone={(m) => {
            setBanner(m);
            invalidate();
          }}
        />
      ) : null}

      {items.length === 0 ? (
        <EmptyState
          title="No content calendar items yet"
          description="Click 'Generate calendar from audit' to turn audited AEO/GEO/SEO gaps into publish-ready briefs."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="space-y-1.5 rounded-card border border-line-subtle bg-surface p-3 lg:col-span-4">
            {items.map((item) => (
              <button
                key={item.item_id}
                type="button"
                onClick={() => setSelectedId(item.item_id)}
                className={`w-full rounded-control border px-3 py-2 text-left text-[12px] ${
                  active?.item_id === item.item_id
                    ? 'border-accent bg-accent-soft text-accent'
                    : 'border-line-subtle bg-canvas/50 text-ink-primary hover:bg-elevated'
                }`}
              >
                <p className="truncate font-medium">{item.title}</p>
                <p className="mt-0.5 font-mono text-[10px] opacity-75">
                  {item.pillar} · {item.status}
                </p>
              </button>
            ))}
          </div>

          <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-4 lg:col-span-8">
            {active ? (
              <>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h3 className="text-[15px] font-semibold text-ink-primary">{active.title}</h3>
                    <p className="font-mono text-[11px] text-ink-muted">
                      Query: {active.target_query} · Status: {active.status}
                    </p>
                  </div>
                  <div className="w-full">
                    <ScheduleContentItem key={active.item_id} itemId={active.item_id} scheduledFor={active.scheduled_for} assignee={active.assignee} onDone={invalidate} />
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      disabled={draftMutation.isPending}
                      onClick={() => draftMutation.mutate(active.item_id)}
                      className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 text-[12px] text-ink-primary hover:bg-elevated"
                    >
                      <FileText className="h-3.5 w-3.5 text-accent" />
                      Generate Draft + Schema
                    </button>
                    <button
                      type="button"
                      disabled={approveMutation.isPending || !active.draft_markdown}
                      onClick={() => approveMutation.mutate(active.item_id)}
                      className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 text-[12px] text-ink-primary hover:bg-elevated disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 text-[var(--status-ok)]" />
                      Approve
                    </button>
                    <button
                      type="button"
                      disabled={publishMutation.isPending || active.status !== 'APPROVED' || !integrationId}
                      onClick={() => publishMutation.mutate(active.item_id)}
                      className="inline-flex items-center gap-1 rounded-control bg-accent px-2.5 py-1 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                    >
                      <Rocket className="h-3.5 w-3.5" />
                      Publish (15 cr)
                    </button>
                  </div>
                </div>

                {active.draft_markdown ? (
                  <pre className="max-h-60 overflow-auto rounded-control border border-line-subtle bg-canvas p-3 font-mono text-[11.5px] whitespace-pre-wrap text-ink-primary">
                    {active.draft_markdown}
                  </pre>
                ) : (
                  <p className="text-[12px] text-ink-muted">
                    Click &ldquo;Generate Draft + Schema&rdquo; to build an answer-first Markdown draft and Article/FAQPage JSON-LD bundle.
                  </p>
                )}

                {active.schema_jsonld ? (
                  <pre className="max-h-40 overflow-auto rounded-control border border-line-subtle bg-elevated p-3 font-mono text-[11px] text-ink-secondary">
                    {active.schema_jsonld}
                  </pre>
                ) : null}

                {active.draft_markdown ? <RepurposePanel key={active.item_id} itemId={active.item_id} /> : null}
              </>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
