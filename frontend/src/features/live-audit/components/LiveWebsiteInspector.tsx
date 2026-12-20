import { useCallback, useEffect, useRef, useState } from 'react';
import { Eye, Globe, Image as ImageIcon, Maximize2, Minimize2, Radio } from 'lucide-react';
import { API_BASE } from '@/api/client';
import type { VisualCaptureManifest } from '@/api/types';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { NotMeasured } from '@/components/trust/NotMeasured';
import type { LiveFindingRecord } from '../hooks/useLiveAuditSession';
import { cn } from '@/lib/cn';

/**
 * Pure coordinate scaling math from Part B:
 * xr = xs * (Wr / Ws), yr = ys * (Hr / Hs)
 */
export function scaleBoxToRendered(
  box: { x: number; y: number; width: number; height: number },
  source: { width: number; height: number },
  rendered: { width: number; height: number },
) {
  if (!source.width || !source.height || !rendered.width || !rendered.height) {
    return { left: 0, top: 0, width: 0, height: 0 };
  }
  const rx = rendered.width / source.width;
  const ry = rendered.height / source.height;
  return {
    left: box.x * rx,
    top: box.y * ry,
    width: box.width * rx,
    height: box.height * ry,
  };
}

export function LiveWebsiteInspector({
  analysisId,
  websiteUrl,
  findings,
  selectedFindingId,
  onSelectFinding,
}: {
  analysisId: string;
  websiteUrl?: string;
  findings: LiveFindingRecord[];
  selectedFindingId: string | null;
  onSelectFinding: (findingId: string) => void;
}) {
  const capturedPages = useLiveAuditStore((s) => s.capturedPages);
  const selectedPageHash = useLiveAuditStore((s) => s.selectedPageHash);
  const activeVisualFocus = useLiveAuditStore((s) => s.activeVisualFocus);
  const activeHighlight = useLiveAuditStore((s) => s.activeHighlight);
  const followLiveAgent = useLiveAuditStore((s) => s.followLiveAgent);
  const selectPageManually = useLiveAuditStore((s) => s.selectPageManually);
  const setFollowLiveAgent = useLiveAuditStore((s) => s.setFollowLiveAgent);

  const [viewMode, setViewMode] = useState<'iframe' | 'screenshot'>('iframe');
  const [zoom, setZoom] = useState<'fit' | '100'>('fit');
  const [renderedSize, setRenderedSize] = useState({ width: 0, height: 0 });
  const imgRef = useRef<HTMLImageElement | null>(null);
  const iframeRef = useRef<HTMLIFrameElement | null>(null);

  const pages = Object.values(capturedPages);
  const activeManifest: VisualCaptureManifest | null =
    (selectedPageHash ? capturedPages[selectedPageHash] : null) ?? pages[0] ?? null;

  const activeSection = activeManifest?.sections.find(
    (s) => s.section_id === activeVisualFocus?.sectionId,
  );

  const effectiveUrl = activeHighlight?.pageUrl || activeManifest?.url || websiteUrl || '';
  const iframeSrc = effectiveUrl
    ? `${API_BASE}/analyses/${analysisId}/pages/render?url=${encodeURIComponent(effectiveUrl)}`
    : null;

  const postHighlight = useCallback(() => {
    if (!iframeRef.current?.contentWindow || !activeHighlight) return;
    iframeRef.current.contentWindow.postMessage(
      {
        type: 'DRISTIK_HIGHLIGHT',
        selector: activeHighlight.selector || 'main, h1, header',
        label: activeHighlight.label || 'Inspecting section',
        color: activeHighlight.color || '#3b82f6',
        box: activeSection
          ? {
              x: activeSection.x,
              y: activeSection.y,
              width: activeSection.width,
              height: activeSection.height,
            }
          : null,
      },
      '*',
    );
  }, [activeHighlight, activeSection]);

  useEffect(() => {
    if (viewMode === 'iframe') {
      postHighlight();
    }
  }, [postHighlight, viewMode]);

  const pageFindings = findings.filter(
    (f) => f.visual_anchor?.page_hash && f.visual_anchor.page_hash === activeManifest?.page_hash,
  );

  const imageSrc = activeManifest
    ? activeManifest.viewport_url ||
      `${API_BASE}/analyses/${analysisId}/visuals/${activeManifest.page_hash}/${activeManifest.capture_id}/assets/viewport.webp`
    : null;

  const updateRenderedSize = () => {
    if (!imgRef.current) return;
    setRenderedSize({
      width: imgRef.current.clientWidth,
      height: imgRef.current.clientHeight,
    });
  };

  const spotlightRect =
    activeManifest && activeSection
      ? scaleBoxToRendered(
          activeSection,
          { width: activeManifest.viewport_width || 1440, height: activeManifest.viewport_height || 900 },
          renderedSize,
        )
      : null;

  return (
    <section
      aria-label="Live Website Inspector"
      className="flex h-full min-h-[540px] flex-col overflow-hidden rounded-card border border-line-subtle bg-surface"
    >
      {/* Browser chrome */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated/60 px-3.5 py-2.5">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <Globe className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
          <span className="truncate font-mono text-[12px] text-ink-primary">
            {effectiveUrl || 'Waiting for website URL…'}
          </span>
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
          <div className="inline-flex rounded-[6px] border border-line-subtle bg-surface p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode('iframe')}
              className={cn(
                'inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium',
                viewMode === 'iframe' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
              )}
            >
              <Globe className="h-3 w-3" />
              Live Site
            </button>
            <button
              type="button"
              onClick={() => setViewMode('screenshot')}
              className={cn(
                'inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium',
                viewMode === 'screenshot' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
              )}
            >
              <ImageIcon className="h-3 w-3" />
              Screenshot
            </button>
          </div>
          <button
            type="button"
            onClick={() => setFollowLiveAgent(!followLiveAgent)}
            className={cn(
              'inline-flex items-center gap-1 rounded-[6px] border px-2 py-1 text-[11px] font-medium transition-colors duration-micro',
              followLiveAgent
                ? 'border-accent bg-accent-soft text-accent'
                : 'border-line-subtle bg-surface text-ink-secondary hover:text-ink-primary',
            )}
          >
            <Radio className="h-3 w-3" />
            {followLiveAgent ? 'Following Live' : 'Follow Live'}
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => (z === 'fit' ? '100' : 'fit'))}
            title={zoom === 'fit' ? 'Actual size' : 'Fit to panel'}
            className="rounded-[6px] border border-line-subtle bg-surface p-1 text-ink-secondary hover:text-ink-primary"
          >
            {zoom === 'fit' ? <Maximize2 className="h-3.5 w-3.5" /> : <Minimize2 className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>

      {/* Page Switcher */}
      {pages.length > 0 ? (
        <div className="flex items-center gap-1.5 overflow-x-auto border-b border-line-subtle bg-canvas/50 px-3 py-1.5">
          {pages.map((p) => {
            const active = p.page_hash === activeManifest?.page_hash;
            return (
              <button
                key={p.page_hash}
                type="button"
                title={p.url}
                onClick={() => selectPageManually(p.page_hash)}
                className={cn(
                  'shrink-0 rounded-[6px] border px-2.5 py-1 font-mono text-[11px] transition-colors duration-micro',
                  active
                    ? 'border-accent bg-accent-soft font-medium text-accent'
                    : 'border-line-subtle bg-surface text-ink-secondary hover:border-line-strong',
                )}
              >
                {(() => {
                  try {
                    return new URL(p.url).pathname || '/';
                  } catch {
                    return p.page_hash.slice(0, 8);
                  }
                })()}
              </button>
            );
          })}
        </div>
      ) : null}

      {/* Live Website Iframe or Screenshot Canvas */}
      <div className="relative flex-1 overflow-auto bg-canvas">
        {viewMode === 'iframe' && iframeSrc ? (
          <iframe
            ref={iframeRef}
            src={iframeSrc}
            title={`Live preview of ${effectiveUrl}`}
            sandbox="allow-same-origin allow-scripts"
            onLoad={postHighlight}
            className="h-full min-h-[480px] w-full border-0 bg-white"
          />
        ) : !activeManifest || !imageSrc ? (
          <div className="flex h-full items-center justify-center p-4">
            <NotMeasured
              status="DATA_UNAVAILABLE"
              reason="No Playwright screenshot captured for this audit yet. Switch to Live Site or wait for visual capture."
              className="max-w-md"
            />
          </div>
        ) : (
          <div className={cn('relative mx-auto inline-block p-4', zoom === 'fit' ? 'w-full' : 'w-max')}>
            <img
              ref={imgRef}
              src={imageSrc}
              alt={`Captured screenshot of ${activeManifest.url}`}
              onLoad={updateRenderedSize}
              className={cn(
                'block rounded-[8px] border border-line-subtle bg-surface',
                zoom === 'fit' ? 'h-auto w-full' : 'max-w-none',
              )}
            />

            {/* Active Section Spotlight */}
            {spotlightRect && spotlightRect.width > 0 ? (
              <div
                style={{
                  left: spotlightRect.left,
                  top: spotlightRect.top,
                  width: spotlightRect.width,
                  height: spotlightRect.height,
                }}
                className="pointer-events-none absolute rounded-[4px] border-2 border-accent bg-accent/10"
              >
                <span className="absolute -top-6 left-0 inline-flex items-center gap-1 rounded bg-accent px-2 py-0.5 text-[10px] font-medium text-white">
                  <Eye className="h-3 w-3" />
                  {activeVisualFocus?.agentName || activeSection?.label || 'Active section'}
                </span>
              </div>
            ) : null}

            {/* Verified Finding Pins */}
            {pageFindings.map((f, idx) => {
              const fid = f.finding_id ?? f.id ?? String(idx);
              const ax = f.visual_anchor?.x;
              const ay = f.visual_anchor?.y;
              if (typeof ax !== 'number' || typeof ay !== 'number') return null;
              const pos = scaleBoxToRendered(
                { x: ax, y: ay, width: 1, height: 1 },
                { width: activeManifest.viewport_width || 1440, height: activeManifest.viewport_height || 900 },
                renderedSize,
              );
              const isSelected = selectedFindingId === fid;
              return (
                <button
                  key={fid}
                  type="button"
                  onClick={() => onSelectFinding(fid)}
                  style={{ left: pos.left, top: pos.top }}
                  title={f.title}
                  className={cn(
                    'absolute -translate-x-1/2 -translate-y-1/2 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white text-[10px] font-bold text-white shadow',
                    isSelected ? 'scale-110 bg-accent' : 'bg-[var(--sev-critical)]',
                  )}
                >
                  {idx + 1}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {activeManifest ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle bg-elevated/60 px-3.5 py-1.5 font-mono text-[10px] text-ink-muted">
          <span>
            Viewport: {activeManifest.viewport_width}×{activeManifest.viewport_height} · Status:{' '}
            {activeManifest.capture_status}
          </span>
          <span>Captured: {new Date(activeManifest.captured_at).toLocaleTimeString()}</span>
        </div>
      ) : null}
    </section>
  );
}
