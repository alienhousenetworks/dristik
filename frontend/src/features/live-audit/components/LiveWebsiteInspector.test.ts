import { scaleBoxToRendered } from './LiveWebsiteInspector';

describe('LiveWebsiteInspector coordinate scaling', () => {
  it('scales section spotlight coordinates proportionally when zoomed or resized', () => {
    const scaled = scaleBoxToRendered(
      { x: 144, y: 180, width: 720, height: 360 },
      { width: 1440, height: 900 },
      { width: 720, height: 450 },
    );
    expect(scaled).toEqual({
      left: 72,
      top: 90,
      width: 360,
      height: 180,
    });
  });

  it('returns zeroed rect safely if source or rendered dimensions are zero', () => {
    expect(
      scaleBoxToRendered({ x: 10, y: 20, width: 100, height: 50 }, { width: 0, height: 900 }, { width: 720, height: 450 }),
    ).toEqual({ left: 0, top: 0, width: 0, height: 0 });
  });
});
