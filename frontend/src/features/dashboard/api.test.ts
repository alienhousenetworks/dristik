import { auditStatusLabel, extractPriorityActions, isRunningAudit } from './api';

describe('isRunningAudit', () => {
  it('treats pipeline stages as running and ignores completed runs', () => {
    expect(isRunningAudit('specialist_execution')).toBe(true);
    expect(isRunningAudit('ingesting')).toBe(true);
    expect(isRunningAudit('queued')).toBe(true);
    expect(isRunningAudit('completed')).toBe(false);
    expect(isRunningAudit('failed')).toBe(false);
  });
});

describe('auditStatusLabel', () => {
  it('shows a finished audit as Completed and keeps live stages running', () => {
    expect(auditStatusLabel('completed')).toBe('Completed');
    expect(auditStatusLabel('FAILED')).toBe('Failed');
    expect(auditStatusLabel('specialist_execution')).toBe('Running · specialist execution');
    expect(auditStatusLabel('queued')).toBe('Running · queued');
  });
});

describe('extractPriorityActions', () => {
  it('reads the backend plan object and maps action fields', () => {
    const actions = extractPriorityActions({
      top_10_actions: {
        actions: [
          {
            rank: 1,
            priority: 'P0',
            action: 'Fix the canonical tag',
            impact: 'High',
            effort: 'Low',
            related_finding_id: 'f-1',
            category: 'technical_seo',
          },
        ],
        total_engineer_hours: 4,
      },
    });

    expect(actions).toEqual([
      {
        title: 'Fix the canonical tag',
        finding_id: 'f-1',
        severity: 'CRITICAL',
        pillar: 'technical_seo',
        impact: 'High',
        effort: 'Low',
        affected_url_count: null,
      },
    ]);
  });

  it('keeps an already-normalized array and ignores a missing plan', () => {
    expect(
      extractPriorityActions({
        top_10_actions: [{ title: 'Ship the sitemap', severity: 'HIGH', finding_id: 'f-2' }],
      }),
    ).toEqual([
      {
        title: 'Ship the sitemap',
        finding_id: 'f-2',
        severity: 'HIGH',
        pillar: undefined,
        impact: null,
        effort: null,
        affected_url_count: null,
      },
    ]);
    expect(extractPriorityActions({ top_10_actions: { actions: [] } })).toEqual([]);
    expect(extractPriorityActions(undefined)).toEqual([]);
    expect(extractPriorityActions({ top_10_actions: { total_engineer_hours: 0 } })).toEqual([]);
  });
});
