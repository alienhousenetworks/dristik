import type { Config } from 'tailwindcss';

/**
 * Theme colours are CSS variables (they switch per theme), so Tailwind cannot
 * parse them to apply an opacity modifier. Without this, `bg-accent/10` and
 * friends generate no CSS at all. color-mix keeps the modifier working.
 */
type ColorFn = (opts: { opacityValue?: string }) => string;
function v(name: string): ColorFn {
  return ({ opacityValue }) =>
    opacityValue === undefined || opacityValue === '1' || opacityValue.startsWith('var(--tw-')
      ? `var(${name})`
      : `color-mix(in srgb, var(${name}) calc(${opacityValue} * 100%), transparent)`;
}

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        canvas: v('--bg-canvas'),
        sidebar: v('--bg-sidebar'),
        surface: v('--bg-surface'),
        elevated: v('--bg-elevated'),
        ink: {
          primary: v('--text-primary'),
          secondary: v('--text-secondary'),
          muted: v('--text-muted'),
        },
        line: {
          subtle: v('--border-subtle'),
          strong: v('--border-strong'),
        },
        accent: {
          DEFAULT: v('--accent-primary'),
          hover: v('--accent-hover'),
          soft: v('--accent-soft'),
          lime: v('--atelier-lime'),
          rust: v('--atelier-rust'),
          slate: v('--atelier-blue'),
        },
        severity: {
          critical: v('--sev-critical'),
          high: v('--sev-high'),
          medium: v('--sev-medium'),
          low: v('--sev-low'),
          info: v('--sev-info'),
        },
        provenance: {
          python: v('--prov-python'),
          external: v('--prov-external'),
          ai: v('--prov-ai'),
          'ai-bg': v('--prov-ai-bg'),
          'external-bg': v('--prov-external-bg'),
          hypothesis: v('--prov-hypothesis'),
          proposed: v('--prov-proposed'),
          unmeasured: v('--prov-unmeasured'),
        },
        status: {
          ok: v('--status-ok'),
          degraded: v('--status-degraded'),
          failed: v('--status-failed'),
          unknown: v('--status-unknown'),
          info: v('--status-info'),
          'ok-bg': v('--status-ok-bg'),
          'degraded-bg': v('--status-degraded-bg'),
          'failed-bg': v('--status-failed-bg'),
          'info-bg': v('--status-info-bg'),
        },
        terminal: v('--bg-terminal'),
      },
      fontFamily: {
        sans: ['"DM Sans"', '-apple-system', 'BlinkMacSystemFont', 'system-ui', 'sans-serif'],
        display: ['"Manrope"', '"DM Sans"', 'system-ui', 'sans-serif'],
        serif: ['"Instrument Serif"', 'Georgia', 'serif'],
        mono: ['"DM Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      borderRadius: {
        card: '4px',
        control: '3px',
        drawer: '6px',
      },
      transitionTimingFunction: {
        DEFAULT: 'cubic-bezier(0.22, 1, 0.36, 1)',
        out: 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
      boxShadow: {
        popover: 'var(--shadow-popover)',
        drawer: 'var(--shadow-drawer)',
      },
      transitionDuration: {
        micro: '150ms',
        dropdown: '180ms',
        page: '200ms',
        drawer: '260ms',
        chart: '380ms',
      },
      maxWidth: {
        workspace: '1440px',
        report: '1100px',
      },
    },
  },
  plugins: [],
};

export default config;
