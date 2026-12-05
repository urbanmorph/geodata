import { describe, it, expect } from 'vitest';
import { paddingForPanelRect, sheetCameraPadding } from '../src/map-padding';

// The viewer re-frames the map when the Filter & export panel is open, padding
// the side the panel occupies. The mobile bottom sheet is full-width; the
// desktop drawer is narrow on the right. Detect by WIDTH — an earlier version
// keyed off the sheet touching the viewport bottom, but once the sheet floats
// above the bottom toolbar that test misfired and padded the RIGHT by the full
// panel width (wider than the canvas), tripping MapLibre's "cannot fit within
// canvas" warning. Regression guard for that.

describe('paddingForPanelRect', () => {
  const base = 20;

  it('no panel → uniform base padding', () => {
    // width 0 is treated as "no occupying panel" by callers; helper still pads.
    expect(paddingForPanelRect({ width: 0, height: 0 }, 390, base)).toEqual({
      top: base, bottom: base, left: base, right: base,
    });
  });

  it('full-width mobile bottom sheet → pads the BOTTOM by its height, never the right', () => {
    const p = paddingForPanelRect({ width: 390, height: 440 }, 390, base);
    expect(p).toEqual({ top: base, bottom: base + 440, left: base, right: base });
    // The bug was right = base + 390 (wider than the 390px canvas).
    expect(p.right).toBe(base);
  });

  it('narrow desktop right drawer → pads the RIGHT by its width', () => {
    expect(paddingForPanelRect({ width: 360, height: 600 }, 1100, base)).toEqual({
      top: base, bottom: base, left: base, right: base + 360,
    });
  });

  it('width at the 70%-of-viewport threshold counts as a bottom sheet', () => {
    const p = paddingForPanelRect({ width: 280, height: 300 }, 400, base); // 280 === 0.7*400
    expect(p.bottom).toBe(base + 300);
    expect(p.right).toBe(base);
  });

  it('defaults base to 20 when omitted', () => {
    expect(paddingForPanelRect({ width: 360, height: 600 }, 1100).right).toBe(20 + 360);
  });
});

describe('paddingForPanelRect: a left drawer (About this layer)', () => {
  it('reserves room on the left on desktop', () => {
    expect(paddingForPanelRect({ width: 360, height: 800 }, 1280, 20, 'left')).toEqual({ top: 20, bottom: 20, left: 380, right: 20 });
  });

  it('is still a bottom sheet on a phone', () => {
    expect(paddingForPanelRect({ width: 390, height: 400 }, 390, 20, 'left')).toEqual({ top: 20, bottom: 420, left: 20, right: 20 });
  });
});

// Audit P6: on a phone the About, Download and Filter sheets cover the lower
// half of the map. The map's own (camera) padding reserves that strip so the
// layer is framed above the sheet, and goes back to none when it closes.
describe('sheetCameraPadding', () => {
  const map = { top: 60, bottom: 784, height: 724 };
  it('pads the bottom by the part of the map the sheet covers', () => {
    expect(sheetCameraPadding(map, { top: 400 })).toEqual({ top: 0, bottom: 384, left: 0, right: 0 });
  });
  it('no sheet, or one below the map, pads nothing', () => {
    expect(sheetCameraPadding(map, null)).toEqual({ top: 0, bottom: 0, left: 0, right: 0 });
    expect(sheetCameraPadding(map, { top: 900 })).toEqual({ top: 0, bottom: 0, left: 0, right: 0 });
  });
  it('leaves at least a band of map to frame into, however tall the sheet', () => {
    expect(sheetCameraPadding(map, { top: 0 }).bottom).toBe(724 - 120);
  });
});
