import { API_BASE } from './client';

export type SseConnectionStatus = 'connected' | 'reconnecting' | 'disconnected';

export interface SseSubscriptionOptions {
  path: string;
  lastSequence?: number;
  onEvent: (payload: unknown, id?: string) => void;
  onStatusChange?: (status: SseConnectionStatus) => void;
  onError?: (error: Error) => void;
  maxRetries?: number;
}

/**
 * Fetch-based SSE client supporting credentials: 'include', Last-Event-ID replay,
 * and exponential backoff reconnection.
 */
export function subscribeSse(options: SseSubscriptionOptions): () => void {
  const {
    path,
    onEvent,
    onStatusChange,
    onError,
    maxRetries = 10,
  } = options;

  let active = true;
  let retries = 0;
  let lastId = options.lastSequence ? String(options.lastSequence) : undefined;
  let controller: AbortController | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  const url = path.startsWith(API_BASE) ? path : `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;

  async function connect() {
    if (!active) return;
    controller = new AbortController();

    try {
      const headers: Record<string, string> = {
        Accept: 'text/event-stream',
      };
      if (lastId) {
        headers['Last-Event-ID'] = lastId;
      }

      const res = await fetch(url, {
        method: 'GET',
        credentials: 'include',
        headers,
        signal: controller.signal,
      });

      if ([401, 403, 404].includes(res.status)) {
        // Signed out, not allowed or deleted: trying again cannot succeed.
        active = false;
        onStatusChange?.('disconnected');
        onError?.(new Error(`SSE stream failed with HTTP ${res.status}`));
        return;
      }
      if (!res.ok || !res.body) {
        throw new Error(`SSE stream failed with HTTP ${res.status}`);
      }

      onStatusChange?.('connected');

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (active) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const frames = buffer.split('\n\n');
        buffer = frames.pop() ?? '';

        for (const frame of frames) {
          let frameId: string | undefined;
          const dataLines: string[] = [];
          for (const line of frame.split('\n')) {
            if (line.startsWith('id:')) {
              frameId = line.slice(3).trim();
            } else if (line.startsWith('data:')) {
              dataLines.push(line.slice(5).trim());
            }
          }
          if (frameId) lastId = frameId;
          if (dataLines.length > 0) {
            // Only a stream that delivers resets the backoff; one that opens and closes keeps backing off.
            retries = 0;
            const raw = dataLines.join('\n');
            try {
              onEvent(JSON.parse(raw), frameId);
            } catch {
              onEvent(raw, frameId);
            }
          }
        }
      }
    } catch (err) {
      if (!active) return;
      const error = err instanceof Error ? err : new Error(String(err));
      onError?.(error);
    }

    if (!active) return;
    if (retries < maxRetries) {
      retries += 1;
      onStatusChange?.('reconnecting');
      const delayMs = Math.min(15000, 1000 * 2 ** (retries - 1));
      retryTimer = setTimeout(() => {
        void connect();
      }, delayMs);
    } else {
      onStatusChange?.('disconnected');
    }
  }

  void connect();

  return () => {
    active = false;
    if (retryTimer) clearTimeout(retryTimer);
    controller?.abort();
    onStatusChange?.('disconnected');
  };
}
