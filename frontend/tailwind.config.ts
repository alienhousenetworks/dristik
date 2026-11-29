import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        canvas: 'var(--bg-canvas)',
        sidebar: 'var(--bg-sidebar)',
        surface: 'var(--bg-surface)',
        elevated: 'var(--bg-elevated)',
        ink: {
          primary: 'var(--text-primary)',
          secondary: 'var(--text-secondary)',
          muted: 'var(--text-muted)',
        },
        line: {
          subtle: 'var(--border-subtle)',
          strong: 'var(--border-strong)',
        },
        accent: {
          DEFAULT: 'var(--accent-primary)',
          hover: 'var(--accent-hover)',
          soft: 'var(--accent-soft)',
        },
        severity: {
          critical: 'var(--sev-critical)',
          high: 'var(--sev-high)',
          medium: 'var(--sev-medium)',
          low: 'var(--sev-low)',
          info: 'var(--sev-info)',
        },
        provenance: {
          python: 'var(--prov-python)',
          external: 'var(--prov-external)',
          ai: 'var(--prov-ai)',
          hypothesis: 'var(--prov-hypothesis)',
          proposed: 'var(--prov-proposed)',
          unmeasured: 'var(--prov-unmeasured)',
        },
        status: {
          ok: 'var(--status-ok)',
          degraded: 'var(--status-degraded)',
          failed: 'var(--status-failed)',
          unknown: 'var(--status-unknown)',
        },
      },
      fontFamily: {
        sans: [
          '-apple-system',
          'BlinkMacSystemFont',
          '"SF Pro Text"',
          '"Inter"',
          'system-ui',
          'sans-serif',
        ],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      borderRadius: {
        card: '12px',
        control: '8px',
        drawer: '16px',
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
