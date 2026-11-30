import { useMemo } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';

export const SEVERITY_COLORS: Record<string, string> = {
  CRITICAL: 'var(--sev-critical)',
  HIGH: 'var(--sev-high)',
  MEDIUM: 'var(--sev-medium)',
  LOW: 'var(--sev-low)',
  INFO: 'var(--sev-info)',
};

export function scoreThresholdColor(score: number): string {
  if (score >= 80) return 'var(--status-ok)';
  if (score >= 50) return 'var(--status-degraded)';
  return 'var(--status-failed)';
}

const TOOLTIP_STYLE = {
  backgroundColor: 'var(--bg-surface)',
  borderColor: 'var(--border-subtle)',
  borderRadius: '8px',
  fontSize: '12px',
  color: 'var(--text-primary)',
};

const AXIS_TICK = { fill: 'var(--text-muted)', fontSize: 11 };

export interface TrendPoint {
  label: string;
  [key: string]: string | number | null | undefined;
}

export interface TrendSeries {
  key: string;
  name: string;
  color: string;
}

export function ScoreTrendChart({
  data,
  series,
  height = 240,
}: {
  data: TrendPoint[];
  series: TrendSeries[];
  height?: number;
}) {
  if (data.length === 0) return null;
  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 10, right: 16, left: -12, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" />
          <XAxis dataKey="label" tick={AXIS_TICK} stroke="var(--border-subtle)" />
          <YAxis domain={[0, 100]} tick={AXIS_TICK} stroke="var(--border-subtle)" />
          <Tooltip contentStyle={TOOLTIP_STYLE} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {series.map((s) => (
            <Line
              key={s.key}
              type="monotone"
              dataKey={s.key}
              name={s.name}
              stroke={s.color}
              strokeWidth={2}
              dot={{ r: 3.5 }}
              activeDot={{ r: 5 }}
              connectNulls={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export interface BarDatum {
  name: string;
  value: number;
  delta?: number | null;
  color?: string;
}

export function HorizontalScoreBarChart({
  data,
  maxValue = 100,
  height,
  unit = '',
  onBarClick,
}: {
  data: BarDatum[];
  maxValue?: number;
  height?: number;
  unit?: string;
  onBarClick?: (name: string) => void;
}) {
  if (data.length === 0) return null;
  const computedHeight = height ?? Math.max(160, Math.min(420, data.length * 36 + 32));
  return (
    <div style={{ width: '100%', height: computedHeight }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="var(--border-subtle)" />
          <XAxis type="number" domain={[0, maxValue]} tick={AXIS_TICK} stroke="var(--border-subtle)" />
          <YAxis
            type="category"
            dataKey="name"
            width={140}
            tick={{ fill: 'var(--text-secondary)', fontSize: 11 }}
            stroke="var(--border-subtle)"
          />
          <Tooltip
            contentStyle={TOOLTIP_STYLE}
            formatter={(val: unknown) => [`${val}${unit}`, 'Value']}
          />
          <Bar
            dataKey="value"
            radius={[0, 4, 4, 0]}
            barSize={18}
            onClick={(entry) => {
              if (onBarClick && entry && typeof entry.name === 'string') {
                onBarClick(entry.name);
              }
            }}
            style={onBarClick ? { cursor: 'pointer' } : undefined}
          >
            {data.map((entry, idx) => (
              <Cell
                key={idx}
                fill={entry.color ?? (maxValue === 100 ? scoreThresholdColor(entry.value) : 'var(--accent-primary)')}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export interface RadarDatum {
  subject: string;
  value: number;
  secondary?: number;
}

export function PillarRadarChart({
  data,
  primaryLabel = 'Score',
  secondaryLabel,
  height = 260,
}: {
  data: RadarDatum[];
  primaryLabel?: string;
  secondaryLabel?: string;
  height?: number;
}) {
  if (data.length < 3) return null;
  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer width="100%" height="100%">
        <RadarChart data={data} cx="50%" cy="50%" outerRadius="72%">
          <PolarGrid stroke="var(--border-subtle)" />
          <PolarAngleAxis dataKey="subject" tick={{ fill: 'var(--text-secondary)', fontSize: 11 }} />
          <PolarRadiusAxis angle={30} domain={[0, 100]} tick={AXIS_TICK} />
          <Tooltip contentStyle={TOOLTIP_STYLE} />
          <Radar
            name={primaryLabel}
            dataKey="value"
            stroke="var(--accent-primary)"
            fill="var(--accent-primary)"
            fillOpacity={0.22}
          />
          {secondaryLabel ? (
            <Radar
              name={secondaryLabel}
              dataKey="secondary"
              stroke="var(--prov-ai)"
              fill="var(--prov-ai)"
              fillOpacity={0.16}
            />
          ) : null}
          {secondaryLabel ? <Legend wrapperStyle={{ fontSize: 12 }} /> : null}
        </RadarChart>
      </ResponsiveContainer>
    </div>
  );
}

export interface DonutSlice {
  name: string;
  value: number;
  color: string;
}

export function DonutBreakdownChart({
  data,
  centerLabel,
  height = 200,
  onSliceClick,
}: {
  data: DonutSlice[];
  centerLabel?: string;
  height?: number;
  onSliceClick?: (name: string) => void;
}) {
  const nonZero = data.filter((d) => d.value > 0);
  const total = nonZero.reduce((sum, d) => sum + d.value, 0);
  if (total === 0) return null;

  return (
    <div className="flex flex-col items-center gap-3 sm:flex-row">
      <div className="relative shrink-0" style={{ width: height, height }}>
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={nonZero}
              dataKey="value"
              nameKey="name"
              cx="50%"
              cy="50%"
              innerRadius="58%"
              outerRadius="84%"
              paddingAngle={2}
              onClick={(entry) => {
                if (onSliceClick && entry && typeof entry.name === 'string') {
                  onSliceClick(entry.name);
                }
              }}
              style={onSliceClick ? { cursor: 'pointer' } : undefined}
            >
              {nonZero.map((entry, idx) => (
                <Cell key={idx} fill={entry.color} stroke="none" />
              ))}
            </Pie>
            <Tooltip contentStyle={TOOLTIP_STYLE} />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
          <span className="tabular-nums font-mono text-[20px] font-semibold text-ink-primary">{total}</span>
          {centerLabel ? <span className="text-[10px] uppercase tracking-wider text-ink-muted">{centerLabel}</span> : null}
        </div>
      </div>
      <ul className="min-w-0 flex-1 space-y-1.5 text-[12px]">
        {nonZero.map((slice) => (
          <li key={slice.name} className="flex items-center justify-between gap-3">
            <button
              type="button"
              disabled={!onSliceClick}
              onClick={() => onSliceClick?.(slice.name)}
              className={`flex items-center gap-2 text-left ${onSliceClick ? 'hover:text-accent' : 'cursor-default'}`}
            >
              <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: slice.color }} />
              <span className="truncate text-ink-secondary">{slice.name}</span>
            </button>
            <span className="tabular-nums font-mono text-ink-primary">
              {slice.value} ({Math.round((slice.value / total) * 100)}%)
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export interface ScatterPoint {
  title: string;
  effort: number; // 1 = Low, 2 = Medium, 3 = High
  impact: number; // 1 = Low, 2 = Medium, 3 = High
  severity: string;
}

export function ImpactEffortScatterChart({
  data,
  height = 280,
}: {
  data: ScatterPoint[];
  height?: number;
}) {
  if (data.length === 0) return null;
  const levelLabel = (v: number) => (v <= 1.5 ? 'Low' : v <= 2.5 ? 'Medium' : 'High');
  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 16, right: 20, left: 4, bottom: 16 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" />
          <ReferenceArea x1={0.5} x2={2} y1={2} y2={3.5} fill="var(--status-ok)" fillOpacity={0.06} />
          <ReferenceLine x={2} stroke="var(--border-strong)" strokeDasharray="4 4" />
          <ReferenceLine y={2} stroke="var(--border-strong)" strokeDasharray="4 4" />
          <XAxis
            type="number"
            dataKey="effort"
            domain={[0.5, 3.5]}
            ticks={[1, 2, 3]}
            tickFormatter={levelLabel}
            name="Effort"
            tick={AXIS_TICK}
            stroke="var(--border-subtle)"
            label={{ value: 'Effort →', position: 'insideBottom', offset: -8, fill: 'var(--text-muted)', fontSize: 11 }}
          />
          <YAxis
            type="number"
            dataKey="impact"
            domain={[0.5, 3.5]}
            ticks={[1, 2, 3]}
            tickFormatter={levelLabel}
            name="Impact"
            tick={AXIS_TICK}
            stroke="var(--border-subtle)"
            label={{ value: 'Impact ↑', angle: -90, position: 'insideLeft', fill: 'var(--text-muted)', fontSize: 11 }}
          />
          <ZAxis range={[70, 70]} />
          <Tooltip
            contentStyle={TOOLTIP_STYLE}
            cursor={{ strokeDasharray: '3 3' }}
            content={({ active, payload }) => {
              const first = payload?.[0];
              if (!active || !first) return null;
              const p = first.payload as ScatterPoint;
              return (
                <div className="max-w-xs rounded-control border border-line-subtle bg-surface p-2.5 text-[12px] shadow">
                  <div className="font-medium text-ink-primary">{p.title}</div>
                  <div className="mt-1 font-mono text-[11px] text-ink-muted">
                    Impact: {levelLabel(p.impact)} · Effort: {levelLabel(p.effort)} · {p.severity}
                  </div>
                </div>
              );
            }}
          />
          <Scatter data={data} name="Actions">
            {data.map((entry, idx) => (
              <Cell
                key={idx}
                fill={SEVERITY_COLORS[entry.severity.toUpperCase()] ?? 'var(--accent-primary)'}
              />
            ))}
          </Scatter>
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

export interface DeltaDatum {
  name: string;
  delta: number;
  current?: number;
  previous?: number;
}

export function DivergingDeltaChart({
  data,
  height,
}: {
  data: DeltaDatum[];
  height?: number;
}) {
  if (data.length === 0) return null;
  const computedHeight = height ?? Math.max(160, Math.min(360, data.length * 36 + 32));
  return (
    <div style={{ width: '100%', height: computedHeight }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="var(--border-subtle)" />
          <XAxis type="number" tick={AXIS_TICK} stroke="var(--border-subtle)" />
          <YAxis
            type="category"
            dataKey="name"
            width={140}
            tick={{ fill: 'var(--text-secondary)', fontSize: 11 }}
            stroke="var(--border-subtle)"
          />
          <ReferenceLine x={0} stroke="var(--border-strong)" />
          <Tooltip
            contentStyle={TOOLTIP_STYLE}
            formatter={(val: unknown) => {
              const n = Number(val);
              return [`${n > 0 ? '+' : ''}${n}`, 'Delta'];
            }}
          />
          <Bar dataKey="delta" barSize={16} radius={[3, 3, 3, 3]}>
            {data.map((d, i) => (
              <Cell
                key={i}
                fill={d.delta > 0 ? 'var(--status-ok)' : d.delta < 0 ? 'var(--status-failed)' : 'var(--text-muted)'}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MiniSparkline({
  values,
  width = 64,
  height = 20,
}: {
  values: number[];
  width?: number;
  height?: number;
}) {
  if (values.length < 2) return null;
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 100);
  const span = max - min || 1;
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * (width - 4) + 2;
      const y = height - 2 - ((v - min) / span) * (height - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');

  return (
    <svg width={width} height={height} className="shrink-0 overflow-visible" aria-hidden="true">
      <polyline
        fill="none"
        stroke="var(--accent-primary)"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts}
      />
    </svg>
  );
}

export interface GraphNode {
  id: string;
  label: string;
  type?: string;
}

export interface GraphEdge {
  source: string;
  target: string;
  relation?: string;
}

export function NodeEdgeGraphView({
  nodes,
  edges,
  maxNodes = 24,
}: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  maxNodes?: number;
}) {
  const layout = useMemo(() => {
    const visible = nodes.slice(0, maxNodes);
    const idSet = new Set(visible.map((n) => n.id));
    const visibleEdges = edges.filter((e) => idSet.has(e.source) && idSet.has(e.target)).slice(0, 60);

    // Group nodes into columns by type for a clean layered DAG look
    const groups = new Map<string, GraphNode[]>();
    for (const n of visible) {
      const key = n.type || 'node';
      const arr = groups.get(key) ?? [];
      arr.push(n);
      groups.set(key, arr);
    }
    const cols = Array.from(groups.entries());
    const colW = 210;
    const rowH = 44;
    const positions = new Map<string, { x: number; y: number }>();

    let maxRows = 1;
    cols.forEach(([, list], cIdx) => {
      maxRows = Math.max(maxRows, list.length);
      list.forEach((n, rIdx) => {
        positions.set(n.id, { x: 24 + cIdx * colW, y: 36 + rIdx * rowH });
      });
    });

    return {
      cols,
      positions,
      visibleEdges,
      width: Math.max(520, cols.length * colW + 40),
      height: Math.max(180, maxRows * rowH + 56),
      truncated: nodes.length > maxNodes,
    };
  }, [nodes, edges, maxNodes]);

  if (nodes.length === 0) return null;

  return (
    <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface p-4">
      <svg width={layout.width} height={layout.height} className="block">
        {layout.cols.map(([type], cIdx) => (
          <text
            key={type}
            x={24 + cIdx * 210}
            y={18}
            fill="var(--text-muted)"
            fontSize={10}
            fontFamily="monospace"
            textAnchor="start"
          >
            {type.toUpperCase()}
          </text>
        ))}
        {layout.visibleEdges.map((e, idx) => {
          const from = layout.positions.get(e.source);
          const to = layout.positions.get(e.target);
          if (!from || !to) return null;
          const x1 = from.x + 150;
          const y1 = from.y + 14;
          const x2 = to.x;
          const y2 = to.y + 14;
          return (
            <path
              key={idx}
              d={`M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`}
              fill="none"
              stroke="var(--border-strong)"
              strokeWidth={1.25}
              opacity={0.75}
            />
          );
        })}
        {Array.from(layout.positions.entries()).map(([id, pos]) => {
          const node = nodes.find((n) => n.id === id);
          const label = (node?.label || id).slice(0, 22);
          return (
            <g key={id} transform={`translate(${pos.x}, ${pos.y})`}>
              <rect
                width={150}
                height={28}
                rx={6}
                fill="var(--bg-elevated)"
                stroke="var(--border-subtle)"
              />
              <text
                x={8}
                y={18}
                fill="var(--text-primary)"
                fontSize={11}
                fontFamily="monospace"
              >
                {label}
              </text>
            </g>
          );
        })}
      </svg>
      {layout.truncated ? (
        <div className="mt-2 text-[11px] text-ink-muted">
          Showing first {maxNodes} of {nodes.length} nodes.
        </div>
      ) : null}
    </div>
  );
}
