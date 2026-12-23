import { isProjectScoped } from '@/app/projectScope';
import { APP_MODES, modeForPath } from './modes';
import { NAV_GROUPS, allGroupItems } from './navigation';

describe('app modes', () => {
  it('opens the mode a link belongs to', () => {
    expect(modeForPath('/execution/run_1')).toBe('audit');
    expect(modeForPath('/reports/run_1')).toBe('report');
    expect(modeForPath('/seo/keyword-research')).toBe('analysis');
    expect(modeForPath('/ask-ai')).toBeNull();
    expect(modeForPath('/billing')).toBeNull();
    expect(modeForPath('/dashboard/portfolio')).toBeNull();
  });

  it('keeps every menu item inside the mode that shows it, so clicking never jumps modes', () => {
    for (const group of NAV_GROUPS.filter((g) => g.mode)) {
      for (const item of [group.entry, ...allGroupItems(group).map((i) => i.to)]) {
        expect([item, modeForPath(item.split(/[?#]/)[0]!)]).toEqual([item, group.mode]);
      }
    }
  });

  it('shows every project page group in a mode or in all of them', () => {
    for (const group of NAV_GROUPS.filter((g) => g.scope === 'project' && !g.mode)) {
      expect(allGroupItems(group).every((i) => modeForPath(i.to) === null && isProjectScoped(i.to))).toBe(true);
    }
    expect(APP_MODES.every((m) => modeForPath(m.entry) === m.id)).toBe(true);
  });
});
