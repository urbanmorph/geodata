// A column's name as a person would read it: "cropping_intensity_index" is "Cropping intensity index",
// "one_ha" "One (hectares)", "dtname" "District". The data's own name stays in exports, and on hover.

/** Short names the boundary sources share, which no rule could spell out. Lowercase. */
const KNOWN: Record<string, string> = {
  stname: 'State', st_name: 'State', statename: 'State', state_ut: 'State', stnm: 'State', sname: 'State', s_name: 'State', state_n: 'State',
  dtname: 'District', dt_name: 'District', dist_name: 'District', dist_nm: 'District', d_name: 'District', districtname: 'District', distnm: 'District', district_n: 'District',
  sdtname: 'Sub-district', subdt_lgd: 'Sub-district code (LGD)', blkname: 'Block', b_name: 'Block', block_name: 'Block',
  gpname: 'Panchayat', gp_name: 'Panchayat', gpcode: 'Panchayat code', vilname11: 'Village (Census 2011)', vilnam_soi: 'Village (Survey of India)', vill_name: 'Village',
  lgd_name: 'Name in LGD', dist_lgd: 'District code (LGD)', state_lgd: 'State code (LGD)', block_lgd: 'Block code (LGD)', vil_lgd: 'Village code (LGD)', lgd_st: 'State code (LGD)', lgd_dt: 'District code (LGD)',
  stcode11: 'State code (Census 2011)', dtcode11: 'District code (Census 2011)', sdtcode11: 'Sub-district code (Census 2011)', vilcode11: 'Village code (Census 2011)',
  ac_name: 'Assembly seat', pc_name: 'Lok Sabha seat', ac_no: 'Assembly seat number', pc_no: 'Lok Sabha seat number',
  ulbname: 'Town', ulbnm: 'Town', wardname: 'Ward', ward_lgd_name: 'Ward', sttnname: 'Station', stn_code: 'Station code', sttntype: 'Station type',
  createdate: 'Created', updateddate: 'Updated', school_nam: 'School', sch_mgmt: 'Run by', sch_cate_1: 'School type', wdpa: 'WDPA', iso_region: 'ISO region', stac_state: 'State', stac_district: 'District', stac_tehsil: 'Tehsil',
};
const UNITS: Record<string, string> = { ha: 'hectares', pct: '%', km: 'km', sqkm: 'sq km', sqm: 'sq m', mm: 'mm', ft: 'ft', kw: 'kW', mw: 'MW' };
const UPPER = new Set(['lgd', 'id', 'iso', 'iata', 'icao', 'gps', 'sc', 'st', 'gp', 'ulb', 'tds', 'ph', 'lulc', 'mws', 'gst', 'goi', 'pmgsy', 'osm', 'url', 'nrld', 'crz', 'rf', 'ndvi']);

export function columnLabel(name: string): string {
  const known = KNOWN[name.toLowerCase()];
  if (known) return known;
  if (/\s/.test(name.trim())) return name.trim(); // already written for people
  const words = name.replace(/([a-z\d])([A-Z])/g, '$1 $2').split(/[_\s]+/).filter(Boolean).map((w) => w.toLowerCase());
  const unit = words.length > 1 ? UNITS[words[words.length - 1]] : undefined;
  if (unit) words.pop();
  const text = words.map((w) => (UPPER.has(w) ? w.toUpperCase() : w)).join(' ');
  return (text.charAt(0).toUpperCase() + text.slice(1) || name) + (unit ? ` (${unit})` : '');
}
