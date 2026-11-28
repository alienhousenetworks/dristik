import React from 'react';
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  ComparisonView,
  ExpandableSection,
  MetricGroup,
  ScoreDisplay,
  StatusIndicator,
  Timeline,
} from './enterprise';

describe('Enterprise UI components', () => {
  it('renders MetricGroup and ScoreDisplay with tabular metrics', () => {
    render(
      <div>
        <ScoreDisplay score={54.4} label="Overall score" />
        <MetricGroup
          items={[
            { label: 'Pages', value: 5 },
            { label: 'Issues', value: 17, tone: 'warn' },
          ]}
        />
      </div>,
    );

    expect(screen.getByText('54.4')).toBeDefined();
    expect(screen.getByText('Pages')).toBeDefined();
    expect(screen.getByText('17')).toBeDefined();
  });

  it('toggles ExpandableSection disclosure without unmounting parent', () => {
    render(
      <ExpandableSection title="Technical performance" subtitle="Crawl budget and latency">
        <p>Detailed remediation evidence</p>
      </ExpandableSection>,
    );

    expect(screen.queryByText('Detailed remediation evidence')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Technical performance/i }));
    expect(screen.getByText('Detailed remediation evidence')).toBeDefined();
  });

  it('renders ComparisonView, StatusIndicator, and Timeline entries', () => {
    render(
      <div>
        <StatusIndicator tone="verified" label="Analysis complete" />
        <ComparisonView
          rows={[{ label: 'Canonical', before: 'Missing', after: 'Self-referencing' }]}
        />
        <Timeline
          items={[
            {
              id: 'run-1',
              date: 'Nov 28, 2026',
              title: 'Latest audit',
              score: 61,
              delta: 6.5,
            },
          ]}
        />
      </div>,
    );

    expect(screen.getByText('Analysis complete')).toBeDefined();
    expect(screen.getByText('Self-referencing')).toBeDefined();
    expect(screen.getByText('+6.5')).toBeDefined();
  });
});
