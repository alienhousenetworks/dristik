import { useMemo, useState } from 'react';
import { ArrowDownUp, Check, ChevronDown, ChevronRight, Copy, Download } from 'lucide-react';
import { cn } from '@/lib/cn';
import { humanize } from './SchemaForm';

type Row = Record<string, unknown>;
const MAX_ROWS = 200;
const MAX_COLUMNS = 8;

function isRecord(v: unknown): v is Row {
  return Boolean(v) && typeof v === 'object' && !Array.isArray(v);
}

function isTable(v: unknown): v is Row[] {
  return Array.isArray(v) && v.length > 0 && v.every(isRecord);
}

function formatScalar(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 3 });
  if (typeof v === 'string') return v;
  if (Array.isArray(v)) return v.every((x) => typeof x !== 'object') ? v.join(', ') : `${v.length} items`;
  return `${Object.keys(v as object).length} fields`;
}

function Cell({ value }: { value: unknown }) {
  const text = formatScalar(value);
  if (typeof value === 'string' && /^https?:\/\//.test(value)) {
    return (
      <a href={value} target="_blank" rel="noreferrer noopener" className="text-accent hover:underline">
        {text}
      </a>
    );
  }
  return <span title={text.length > 60 ? text : undefined}>{text.length > 120 ? `${text.slice(0, 117)}…` : text}</span>;
}

/** Columns that carry the most information: filled, scalar values first. */
function pickColumns(rows: Row[]): string[] {
  const score = new Map<string, number>();
  for (const r of rows.slice(0, 50)) {
    for (const [k, v] of Object.entries(r)) {
      const filled = v !== null && v !== undefined && v !== '';
      const scalar = typeof v !== 'object' || (Array.isArray(v) && v.every((x) => typeof x !== 'object'));
      score.set(k, (score.get(k) ?? 0) + (filled ? 1 : 0) + (scalar ? 1 : 0));
    }
  }
  return [...score.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => k).slice(0, MAX_COLUMNS);
}

function DataTable({ rows }: { rows: Row[] }) {
  const columns = useMemo(() => pickColumns(rows), [rows]);
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    return [...rows].sort((a, b) => {
      const x = a[sort.key];
      const y = b[sort.key];
      if (typeof x === 'number' && typeof y === 'number') return (x - y) * sort.dir;
      return String(x ?? '').localeCompare(String(y ?? '')) * sort.dir;
    });
  }, [rows, sort]);
  const shown = sorted.slice(0, MAX_ROWS);

  return (
    <div className="overflow-x-auto rounded-card border border-line-subtle">
      <table className="min-w-full text-left text-[12px]">
        <thead className="bg-elevated text-ink-muted">
          <tr>
            <th className="w-6" />
            {columns.map((c) => (
              <th key={c} className="whitespace-nowrap px-3 py-2 font-medium">
                <button
                  type="button"
                  className="inline-flex items-center gap-1 hover:text-ink-primary"
                  onClick={() => setSort((s) => (s?.key === c ? { key: c, dir: s.dir === 1 ? -1 : 1 } : { key: c, dir: 1 }))}
                  aria-label={`Sort by ${humanize(c)}`}
                >
                  {humanize(c)}
                  <ArrowDownUp className={cn('h-3 w-3', sort?.key === c ? 'text-accent' : 'opacity-40')} />
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((row, i) => (
            <FragmentRow key={i} row={row} columns={columns} open={open === i} onToggle={() => setOpen(open === i ? null : i)} />
          ))}
        </tbody>
      </table>
      {rows.length > MAX_ROWS ? (
        <div className="border-t border-line-subtle bg-elevated px-3 py-1.5 text-[11px] text-ink-muted">
          Showing {MAX_ROWS} of {rows.length.toLocaleString()} rows. Download the JSON for all of them.
        </div>
      ) : null}
    </div>
  );
}

function FragmentRow({ row, columns, open, onToggle }: { row: Row; columns: string[]; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr className="border-t border-line-subtle align-top hover:bg-elevated/60">
        <td className="pl-2 pt-2">
          <button type="button" onClick={onToggle} aria-expanded={open} aria-label={open ? 'Hide row details' : 'Show row details'} className="text-ink-muted hover:text-ink-primary">
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </button>
        </td>
        {columns.map((c) => (
          <td key={c} className="max-w-[320px] px-3 py-2 text-ink-primary">
            <Cell value={row[c]} />
          </td>
        ))}
      </tr>
      {open ? (
        <tr className="border-t border-line-subtle bg-elevated/40">
          <td />
          <td colSpan={columns.length} className="px-3 py-3">
            <KeyValues data={row} depth={1} />
          </td>
        </tr>
      ) : null}
    </>
  );
}

function KeyValues({ data, depth = 0 }: { data: Row; depth?: number }) {
  const entries = Object.entries(data);
  if (!entries.length) return <p className="text-[12px] text-ink-muted">No fields.</p>;
  return (
    <dl className="grid gap-x-4 gap-y-2 text-[12px] sm:grid-cols-[minmax(140px,max-content)_1fr]">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-medium text-ink-secondary">{humanize(k)}</dt>
          <dd className="min-w-0 text-ink-primary">
            <Value value={v} depth={depth + 1} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Value({ value, depth }: { value: unknown; depth: number }) {
  const [open, setOpen] = useState(depth < 2);
  if (isTable(value)) {
    return open ? (
      <div className="space-y-1">
        <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setOpen(false)}>
          Hide {value.length} rows
        </button>
        <DataTable rows={value} />
      </div>
    ) : (
      <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setOpen(true)}>
        Show {value.length} rows
      </button>
    );
  }
  if (isRecord(value)) {
    if (depth > 4) return <pre className="whitespace-pre-wrap break-all font-mono text-[11px]">{JSON.stringify(value, null, 2)}</pre>;
    return open ? (
      <div className="rounded-control border border-line-subtle p-2">
        <KeyValues data={value} depth={depth} />
      </div>
    ) : (
      <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setOpen(true)}>
        Show {Object.keys(value).length} fields
      </button>
    );
  }
  return <span className="break-words"><Cell value={value} /></span>;
}

function download(data: unknown, filename: string) {
  const blob = new Blob([typeof data === 'string' ? data : JSON.stringify(data, null, 2)], {
    type: typeof data === 'string' ? 'text/plain' : 'application/json',
  });
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(href);
}

/** Readable view of any payload (tables for record lists, labelled fields for objects), no toolbar. */
export function FormattedData({ data, className }: { data: unknown; className?: string }) {
  if (data === null || data === undefined || (Array.isArray(data) && data.length === 0)) {
    return <p className={cn('text-[12px] text-ink-muted', className)}>No data.</p>;
  }
  if (typeof data === 'string') return <p className={cn('whitespace-pre-wrap text-[12px] text-ink-primary', className)}>{data}</p>;
  if (isTable(data)) return <div className={className}><DataTable rows={data} /></div>;
  if (isRecord(data)) {
    return (
      <div className={cn('rounded-control border border-line-subtle bg-surface p-3', className)}>
        <KeyValues data={data} />
      </div>
    );
  }
  if (Array.isArray(data)) return <p className={cn('text-[12px]', className)}><Cell value={data} /></p>;
  return <p className={cn('text-[12px]', className)}><Cell value={data} /></p>;
}

/** Renders any API result: tables for record lists, fields for objects, text as text. */
export function ResultView({ data, filename }: { data: unknown; filename: string }) {
  const [copied, setCopied] = useState(false);
  const [raw, setRaw] = useState(false);
  const json = useMemo(() => (typeof data === 'string' ? data : JSON.stringify(data, null, 2)), [data]);

  let body: React.ReactNode;
  if (raw || typeof data === 'string') {
    body = <pre className="max-h-[520px] overflow-auto rounded-card border border-line-subtle bg-elevated p-3 font-mono text-[11px] leading-relaxed text-ink-primary">{json}</pre>;
  } else if (data === null || data === undefined || (Array.isArray(data) && data.length === 0)) {
    body = <p className="rounded-card border border-line-subtle bg-surface px-3 py-4 text-[13px] text-ink-muted">No data returned.</p>;
  } else if (isTable(data)) {
    body = <DataTable rows={data} />;
  } else if (isRecord(data)) {
    body = (
      <div className="rounded-card border border-line-subtle bg-surface p-3">
        <KeyValues data={data} />
      </div>
    );
  } else {
    body = <p className="text-[13px]"><Cell value={data} /></p>;
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-end gap-2 text-[11px]">
        {typeof data !== 'string' ? (
          <button type="button" onClick={() => setRaw((r) => !r)} className="rounded-control border border-line-subtle px-2 py-1 text-ink-secondary hover:bg-elevated">
            {raw ? 'Formatted' : 'Raw JSON'}
          </button>
        ) : null}
        <button
          type="button"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(json);
              setCopied(true);
              window.setTimeout(() => setCopied(false), 1500);
            } catch {
              /* clipboard unavailable (insecure context) */
            }
          }}
          className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-ink-secondary hover:bg-elevated"
        >
          {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />} {copied ? 'Copied' : 'Copy'}
        </button>
        <button
          type="button"
          onClick={() => download(data, filename)}
          className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-ink-secondary hover:bg-elevated"
        >
          <Download className="h-3 w-3" /> Download
        </button>
      </div>
      {body}
    </div>
  );
}
