import { describe, it, expect } from 'vitest';
import { wardPopupRows } from '../src/locate-format';
import { popupEntries } from '../src/popup-value';

// A ward map's pop-up leads with the ward's number and official name, from the ward-index sidecar the page
// already reads, when the rows it shows lack them: Kalyan-Dombivli shows only "Ward No.15" (req_7qJFctsE7z,
// "can you list the areas name here"); Greater Bengaluru's number and name sat past the ten rows shown
// (req_mOZLGaCy83, "Ward not showing").
const KDMC = {
  numberCol: 'sourcewardcode', nameLabel: 'Name',
  rows: [
    { no: '1', name: 'Umbarde, Wadeghar, Sapad', nameLocal: 'उंबर्डे, वाडेघर, सापाड' },
    { no: '114', name: '', nameLocal: 'भोपर-संदप' },
    { no: '7', name: '' },
  ],
};
const GBA = {
  numberCol: 'ward_id', groupCol: 'Corporation', nameLabel: 'Area',
  rows: [{ no: '1', group: 'North', name: 'Kempegowda' }, { no: '1', group: 'South', name: 'Jayanagar' }],
};
const rows = (props: Record<string, unknown>, idx: Parameters<typeof wardPopupRows>[1], max = 10) =>
  wardPopupRows(props, idx, popupEntries(props, max));

describe('wardPopupRows', () => {
  it('adds the name to a ward shown only by number', () => {
    expect(rows({ sourcewardcode: 1, ward_lgd_name: 'Ward No.1' }, KDMC)).toEqual([['Ward name', 'Umbarde, Wadeghar, Sapad']]);
    expect(rows({ sourcewardcode: '1.0' }, KDMC)).toEqual([['Ward name', 'Umbarde, Wadeghar, Sapad']]);
  });

  it('falls back to the local-script name when there is no English one', () => {
    expect(rows({ sourcewardcode: 114 }, KDMC)).toEqual([['Ward name', 'भोपर-संदप']]);
  });

  it('adds nothing without a sidecar row', () => {
    expect(rows({ sourcewardcode: 999 }, KDMC)).toEqual([]);
    expect(rows({ other: 1 }, KDMC)).toEqual([]);
    expect(rows({ sourcewardcode: 1 }, null)).toEqual([]);
    expect(wardPopupRows(null, KDMC, [])).toEqual([]);
  });

  it('adds no name when the ward has none, or the rows shown already carry it', () => {
    expect(rows({ sourcewardcode: 7 }, KDMC)).toEqual([]);
    expect(rows({ sourcewardcode: 1, ward_name: ' umbarde, wadeghar, sapad ' }, KDMC)).toEqual([]);
  });

  it('leads with the number and name when both sit past the rows shown', () => {
    const props = { a: 1, b: 2, c: 3, Corporation: 'South', ward_id: 1, ward_name: 'Jayanagar' };
    expect(rows(props, GBA, 3)).toEqual([['Ward', '1'], ['Ward name', 'Jayanagar']]);
    expect(rows(props, GBA, 10)).toEqual([]);
  });

  it('reads wards numbered per sub-body by their group', () => {
    expect(rows({ ward_id: 1, Corporation: 'South' }, GBA)).toEqual([['Ward name', 'Jayanagar']]);
    expect(rows({ ward_id: 1, Corporation: 'East' }, GBA)).toEqual([]);
  });
});
