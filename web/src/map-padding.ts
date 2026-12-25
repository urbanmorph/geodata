// Pure decision for how the map should be padded while a side panel (Filter
// & export on the right, About this layer on the left) is open, so the fitted data frames clear of the panel.
//
// Detect the panel kind by WIDTH relative to the viewport: a full-width panel
// is the mobile bottom sheet (reserve vertical room below the data); a narrow
// panel is the desktop right drawer (reserve room on the right). Keyed off
// width, not the sheet's bottom edge — the sheet floats above the bottom
// toolbar on mobile, so a "touches the viewport bottom" test would misclassify
// it as a side drawer and pad the right by the full panel width, which exceeds
// the canvas and trips MapLibre's "cannot fit within canvas" warning.
//
// Extracted from map.ts so it unit-tests without importing MapLibre.

export type Padding = { top: number; bottom: number; left: number; right: number };

/** The padding of a fit with no panel open. Desktop keeps 60 px at the top for
 *  the controls over the map; on a phone the zoom buttons sit at the right edge,
 *  clear of a fitted India, so top and bottom match and the map is centred
 *  instead of sitting low under empty space. */
export function basePadding(mobile: boolean): Padding {
  return mobile ? { top: 20, bottom: 20, left: 20, right: 20 } : { top: 60, bottom: 20, left: 20, right: 20 };
}

/** The least height of map kept clear above a phone sheet, so a fit always has room. */
const MIN_CLEAR_MAP = 120;

/** The map's own (camera) padding while a phone sheet is open: the strip of the
 *  map the sheet covers, so fits and the centre sit above the sheet. None when
 *  no sheet is open or it starts below the map. */
export function sheetCameraPadding(
  mapRect: { top: number; bottom: number; height: number },
  sheetRect: { top: number } | null,
): Padding {
  const covered = sheetRect ? Math.max(0, mapRect.bottom - Math.max(sheetRect.top, mapRect.top)) : 0;
  return { top: 0, bottom: Math.min(covered, Math.max(0, mapRect.height - MIN_CLEAR_MAP)), left: 0, right: 0 };
}

export function paddingForPanelRect(
  r: { width: number; height: number },
  vw: number,
  base = 20,
  side: 'left' | 'right' = 'right',
): Padding {
  if (r.width >= vw * 0.7) {
    return { top: base, bottom: base + r.height, left: base, right: base };
  }
  return { top: base, bottom: base, left: base, right: base, [side]: base + r.width };
}

/** The larger of each side of two paddings. */
export function maxPadding(a: Padding, b: Padding): Padding {
  return {
    top: Math.max(a.top, b.top), bottom: Math.max(a.bottom, b.bottom),
    left: Math.max(a.left, b.left), right: Math.max(a.right, b.right),
  };
}

/** Room for the search box above a searched place and its card below (on a phone the card takes up to 40% of the
 *  map: .map-find in the template). On a small map both give way: with no room left MapLibre would not move at all. */
export function searchPadding(map: { width: number; height: number }, mobile: boolean): Padding {
  const want = mobile
    ? { top: 80, bottom: Math.ceil(map.height * 0.4) + 12, left: 40, right: 40 }
    : { top: 130, bottom: 110, left: 160, right: 160 };
  const share = (size: number, a: number, b: number): number =>
    Math.min(1, (size - Math.min(MIN_CLEAR_MAP, size / 3)) / (a + b));
  const y = share(map.height, want.top, want.bottom);
  const x = share(map.width, want.left, want.right);
  return { top: Math.floor(want.top * y), bottom: Math.floor(want.bottom * y), left: Math.floor(want.left * x), right: Math.floor(want.right * x) };
}
