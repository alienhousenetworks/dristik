export interface KeywordRecord {
  keyword: string;
  volume: string;
  difficulty: string;
  intent: 'Informational' | 'Commercial' | 'Transactional' | 'Navigational' | 'Local';
  cpc: string;
  currentRank: string;
  rankingUrl: string;
  source: string;
}

export interface DemandKeywordView {
  hasConnectedDemandProvider: boolean;
  measuredEmpty: boolean;
  propertyMismatch: boolean;
  mismatchNote: string;
  keywords: KeywordRecord[];
}

const SOURCE_LABELS: Record<string, string> = {
  google_search_console: 'Google Search Console',
  dataforseo: 'DataForSEO',
  serp_tracker: 'SERP tracker',
};

const CONNECTED = new Set(['MEASURED', 'NO_DATA', 'CONNECTED', 'AVAILABLE']);

function rowsOf(value: unknown): Array<Record<string, any>> {
  return Array.isArray(value) ? value.filter((row) => row && typeof row === 'object') : [];
}

function finiteNumber(value: unknown): number | null {
  if (value == null || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function classifyIntent(text: string, url: string): KeywordRecord['intent'] {
  const blob = `${text} ${url}`.toLowerCase();
  if (/(pricing|buy|shop|checkout|cart|product|order|subscribe)/.test(blob)) return 'Transactional';
  if (/(compare|vs|best|review|alternative|solution|service|enterprise)/.test(blob)) return 'Commercial';
  if (/(how|what|why|guide|blog|docs|faq|tutorial|learn)/.test(blob)) return 'Informational';
  if (/(contact|location|store|near me|address)/.test(blob)) return 'Local';
  return 'Navigational';
}

function sourceLabel(source: unknown): string {
  const raw = String(source || '').trim();
  if (!raw) return 'Connected provider';
  return raw
    .split('+')
    .map((part) => SOURCE_LABELS[part.trim()] || part.trim())
    .filter(Boolean)
    .join(' + ');
}

function slotFor(map: Map<string, Record<string, any>>, order: string[], text: string): Record<string, any> | null {
  const key = text.trim().toLowerCase().replace(/\s+/g, ' ');
  if (!key) return null;
  let slot = map.get(key);
  if (!slot) {
    slot = {
      keyword: text.trim(),
      url: '',
      search_volume: null,
      difficulty: null,
      cpc: null,
      position: null,
      impressions: null,
      source: '',
      sources: [] as string[],
    };
    map.set(key, slot);
    order.push(key);
  }
  return slot;
}

function addSource(slot: Record<string, any>, name: unknown) {
  const label = String(name || '').trim();
  if (label && !slot.sources.includes(label)) slot.sources.push(label);
}

function mergeProviderRows(report: any): Array<Record<string, any>> {
  const demand = report?.search_demand || {};
  const gsc = report?.google_performance?.search_console || {};
  const direct = rowsOf(demand.keywords);
  if (direct.length) return direct;

  const map = new Map<string, Record<string, any>>();
  const order: string[] = [];

  for (const row of rowsOf(demand.queries)) {
    const slot = slotFor(map, order, String(row.query || row.keyword || ''));
    if (!slot) continue;
    if (!slot.url) slot.url = String(row.page || row.url || '');
    if (slot.impressions == null && row.impressions != null) slot.impressions = row.impressions;
    if (slot.position == null && row.position != null) slot.position = row.position;
    if (slot.clicks == null && row.clicks != null) slot.clicks = row.clicks;
    addSource(slot, row.source || 'google_search_console');
  }

  for (const row of rowsOf(gsc.queries).concat(rowsOf(gsc.top_queries))) {
    const slot = slotFor(map, order, String(row.query || row.keyword || row.keys?.[0] || ''));
    if (!slot) continue;
    if (!slot.url) slot.url = String(row.page || row.url || '');
    if (slot.impressions == null && row.impressions != null) slot.impressions = row.impressions;
    if (slot.position == null && row.position != null) slot.position = row.position;
    if (slot.clicks == null && row.clicks != null) slot.clicks = row.clicks;
    addSource(slot, 'google_search_console');
  }

  for (const row of rowsOf(demand.keyword_metrics)) {
    const slot = slotFor(map, order, String(row.keyword || row.query || ''));
    if (!slot) continue;
    if (slot.search_volume == null && row.search_volume != null) slot.search_volume = row.search_volume;
    const difficulty = row.keyword_difficulty ?? row.difficulty;
    if (slot.difficulty == null && difficulty != null) slot.difficulty = difficulty;
    const cpc = row.cpc_usd ?? row.cpc;
    if (slot.cpc == null && cpc != null) slot.cpc = cpc;
    if (slot.position == null && row.position != null) slot.position = row.position;
    if (!slot.url) slot.url = String(row.page || row.url || row.target_url || '');
    addSource(slot, row.source || row.provider || 'dataforseo');
  }

  for (const row of rowsOf(demand.serp_rows)) {
    const slot = slotFor(map, order, String(row.keyword || row.query || ''));
    if (!slot) continue;
    const position = row.position ?? row.current_position;
    if (position != null) slot.position = position;
    if (!slot.url) slot.url = String(row.page || row.url || row.target_url || '');
    addSource(slot, row.source || 'serp_tracker');
  }

  return order.map((key) => {
    const slot = map.get(key)!;
    slot.source = slot.sources.join(' + ');
    return slot;
  });
}

function toRecord(row: Record<string, any>, fallbackUrl: string): KeywordRecord | null {
  const keyword = String(row.keyword || row.query || '').trim();
  if (!keyword) return null;
  const rankingUrl = String(row.url || row.page || row.target_url || fallbackUrl || '');
  const volume = finiteNumber(row.search_volume);
  const impressions = finiteNumber(row.impressions);
  const difficulty = finiteNumber(row.difficulty ?? row.keyword_difficulty);
  const cpc = finiteNumber(row.cpc ?? row.cpc_usd);
  const position = finiteNumber(row.position);
  return {
    keyword,
    volume: volume != null
      ? volume.toLocaleString()
      : impressions != null
        ? `${impressions.toLocaleString()} impr.`
        : 'Unmeasured',
    difficulty: difficulty != null ? `${Math.round(difficulty)}/100` : 'Unmeasured',
    intent: classifyIntent(keyword, rankingUrl),
    cpc: cpc != null ? `$${cpc.toFixed(2)}` : 'Unmeasured',
    currentRank: position != null ? `Pos ${position.toFixed(1)}` : 'Unmeasured',
    rankingUrl,
    source: sourceLabel(row.provider || row.source),
  };
}

export function resolveDemandKeywords(report: any, pages: Array<Record<string, any>> = []): DemandKeywordView {
  const demand = report?.search_demand || {};
  const gsc = report?.google_performance?.search_console || {};
  const status = String(demand.status || '').toUpperCase();
  const gscState = String(gsc.state || '').toUpperCase();
  const mismatchNote = String(demand.note || gsc.notice || '').trim();
  if (status === 'PROPERTY_MISMATCH' || gscState === 'PROPERTY_MISMATCH') {
    return {
      hasConnectedDemandProvider: false,
      measuredEmpty: false,
      propertyMismatch: true,
      mismatchNote: mismatchNote || 'This Google account has no Search Console property for this domain.',
      keywords: [],
    };
  }
  const measuredRows = mergeProviderRows(report).map((row) => toRecord(row, String(report?.website_url || ''))).filter(Boolean) as KeywordRecord[];
  const connected = CONNECTED.has(status) || CONNECTED.has(gscState) || measuredRows.length > 0;

  if (!connected) {
    const extracted: KeywordRecord[] = [];
    for (const page of pages) {
      const h1 = Array.isArray(page.h1) ? page.h1[0] : page.h1;
      const topic = String(h1 || page.title || '').trim();
      if (!topic) continue;
      extracted.push({
        keyword: topic,
        volume: 'Unconnected',
        difficulty: 'Unconnected',
        intent: classifyIntent(topic, String(page.url || '')),
        cpc: 'Unconnected',
        currentRank: 'Unconnected',
        rankingUrl: String(page.url || ''),
        source: 'Crawled DOM Topic',
      });
    }
    return { hasConnectedDemandProvider: false, measuredEmpty: false, propertyMismatch: false, mismatchNote: '', keywords: extracted };
  }

  if (!measuredRows.length) {
    return { hasConnectedDemandProvider: true, measuredEmpty: true, propertyMismatch: false, mismatchNote: '', keywords: [] };
  }

  return { hasConnectedDemandProvider: true, measuredEmpty: false, propertyMismatch: false, mismatchNote: '', keywords: measuredRows };
}
