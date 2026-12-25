import { useCallback, useEffect, useRef, useState } from 'react';
import { ExternalLink, Globe, Radio, RotateCw } from 'lucide-react';
import { API_BASE } from '@/api/client';
import type { VisualCaptureManifest } from '@/api/types';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

/** How long after the frame loads to wait for the page's "ready" message before calling it failed. */
const READY_GRACE_MS = 1500;

type FrameState = 'loading' | 'ready' | 'failed';

function isNonHtmlUrl(rawUrl?: string | null): boolean {
  if (!rawUrl) return false;
  try {
    const pathname = new URL(/^https?:\/\//i.test(rawUrl) ? rawUrl : `https://${rawUrl}`).pathname.toLowerCase();
    return /\.(xml|json|txt|csv|pdf|rss|atom|yaml|yml|map|js|css|svg|png|jpe?g|webp|gif|ico|woff2?|mp4|zip)$/.test(pathname);
  } catch {
    return false;
  }
}

function pageLabel(page: VisualCaptureManifest): string {
  try {
    return new URL(page.url).pathname || '/';
  } catch {
    return page.page_hash.slice(0, 8);
  }
}

/**
 * The audited website itself, live, with the section being checked highlighted.
 *
 * The page is sandboxed without `allow-same-origin`: its scripts run, but in an opaque origin, so
 * they cannot read or act with the signed-in Dristik session.
 */
export function LiveWebsiteInspector({ analysisId, websiteUrl }: { analysisId: string; websiteUrl?: string }) {
  const capturedPages = useLiveAuditStore((s) => s.capturedPages);
  const selectedPageHash = useLiveAuditStore((s) => s.selectedPageHash);
  const activeVisualFocus = useLiveAuditStore((s) => s.activeVisualFocus);
  const activeHighlight = useLiveAuditStore((s) => s.activeHighlight);
  const followLiveAgent = useLiveAuditStore((s) => s.followLiveAgent);
  const selectPageManually = useLiveAuditStore((s) => s.selectPageManually);
  const setFollowLiveAgent = useLiveAuditStore((s) => s.setFollowLiveAgent);

  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [frame, setFrame] = useState<FrameState>('loading');
  const [attempt, setAttempt] = useState(0);

  const pages = Object.values(capturedPages);
  const activePage = (selectedPageHash ? capturedPages[selectedPageHash] : null) ?? pages[0] ?? null;
  const activeSection = activePage?.sections.find((s) => s.section_id === activeVisualFocus?.sectionId);

  const candidateHighlightUrl = activeHighlight?.pageUrl && !isNonHtmlUrl(activeHighlight.pageUrl) ? activeHighlight.pageUrl : '';
  const candidateActiveUrl = activePage?.url && !isNonHtmlUrl(activePage.url) ? activePage.url : '';
  const pageUrl = candidateHighlightUrl || candidateActiveUrl || websiteUrl || '';
  const openUrl = pageUrl && !/^https?:\/\//i.test(pageUrl) ? `https://${pageUrl}` : pageUrl;
  const src = pageUrl
    ? `${API_BASE}/analyses/${analysisId}/pages/render?url=${encodeURIComponent(pageUrl)}`
    : null;

  const postHighlight = useCallback(() => {
    if (!iframeRef.current?.contentWindow || !activeHighlight) return;
    // The sandboxed page has an opaque origin, so '*' is the only target that reaches it.
    iframeRef.current.contentWindow.postMessage(
      {
        type: 'DRISTIK_HIGHLIGHT',
        selector: activeHighlight.selector || 'main, h1, header',
        label: activeHighlight.label || 'Inspecting section',
        color: activeHighlight.color || '#3b82f6',
        box: activeSection
          ? { x: activeSection.x, y: activeSection.y, width: activeSection.width, height: activeSection.height }
          : null,
      },
      '*',
    );
  }, [activeHighlight, activeSection]);

  useEffect(postHighlight, [postHighlight]);

  const graceTimer = useRef<number | undefined>(undefined);
  useEffect(() => {
    setFrame('loading');
    const onMessage = (ev: MessageEvent) => {
      if (ev.source !== iframeRef.current?.contentWindow) return;
      if ((ev.data as { type?: string } | null)?.type === 'DRISTIK_FRAME_READY') {
        window.clearTimeout(graceTimer.current);
        setFrame('ready');
      }
    };
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('message', onMessage);
      window.clearTimeout(graceTimer.current);
    };
  }, [src, attempt]);

  const onLoad = () => {
    postHighlight();
    window.clearTimeout(graceTimer.current);
    graceTimer.current = window.setTimeout(() => setFrame((s) => (s === 'loading' ? 'failed' : s)), READY_GRACE_MS);
  };

  return (
    <section
      aria-label="Live website"
      className="flex h-full min-h-[540px] flex-col overflow-hidden rounded-card border border-line-subtle bg-surface"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated/60 px-3.5 py-2.5">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <Globe className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
          <span className="truncate font-mono text-[12px] text-ink-primary">{pageUrl || 'Waiting for website URL…'}</span>
          {activeHighlight?.label ? (
            <span
              className="hidden shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold text-white sm:inline-block"
              style={{ backgroundColor: activeHighlight.color || '#3b82f6' }}
            >
              {activeHighlight.label}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            aria-pressed={followLiveAgent}
            onClick={() => setFollowLiveAgent(!followLiveAgent)}
            className={cn(
              'inline-flex items-center gap-1 rounded-[6px] border px-2 py-1 text-[11px] font-medium transition-colors duration-micro',
              followLiveAgent
                ? 'border-accent bg-accent-soft text-accent'
                : 'border-line-subtle bg-surface text-ink-secondary hover:text-ink-primary',
            )}
          >
            <Radio className="h-3 w-3" />
            {followLiveAgent ? 'Following live' : 'Follow live'}
          </button>
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            title="Reload the page"
            aria-label="Reload the page"
            className="rounded-[6px] border border-line-subtle bg-surface p-1 text-ink-secondary hover:text-ink-primary"
          >
            <RotateCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {pages.length > 0 ? (
        <div className="flex items-center gap-1.5 overflow-x-auto border-b border-line-subtle bg-canvas/50 px-3 py-1.5">
          {pages.map((p) => (
            <button
              key={p.page_hash}
              type="button"
              title={p.url}
              onClick={() => selectPageManually(p.page_hash)}
              className={cn(
                'shrink-0 rounded-[6px] border px-2.5 py-1 font-mono text-[11px] transition-colors duration-micro',
                p.page_hash === activePage?.page_hash
                  ? 'border-accent bg-accent-soft font-medium text-accent'
                  : 'border-line-subtle bg-surface text-ink-secondary hover:border-line-strong',
              )}
            >
              {pageLabel(p)}
            </button>
          ))}
        </div>
      ) : null}

      <div className="relative flex-1 overflow-hidden bg-canvas">
        {src ? (
          <iframe
            key={`${src}#${attempt}`}
            ref={iframeRef}
            src={src}
            title={`Live view of ${pageUrl}`}
            sandbox="allow-scripts"
            onLoad={onLoad}
            className={cn('h-full min-h-[480px] w-full border-0 bg-white', frame === 'failed' && 'invisible')}
          />
        ) : null}
        {frame === 'failed' ? (
          <div role="alert" className="absolute inset-0 flex flex-col items-center justify-center gap-3 p-6 text-center">
            <p className="max-w-md text-[13px] text-ink-secondary">
              This page could not be shown here. The website may be blocking automated visitors or may be down. The audit
              is not affected.
            </p>
            <a
              href={openUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
            >
              Open in a new tab <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        ) : null}
      </div>

      <div className="border-t border-line-subtle bg-elevated/60 px-3.5 py-1.5 text-[11px] text-ink-muted">
        The website as it is right now. Findings keep the screenshots taken during the audit.
      </div>
    </section>
  );
}
