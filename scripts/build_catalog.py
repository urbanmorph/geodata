"""
Constants and helpers for the catalog: levels, categories, per-source
attribution (ATTR), the yashveer-hosted sources and their LAYERS rows (plus the
ingest manifest's rows), imported by bake_whole_layer, populate_source_check
and several bakes.

The full rebuild that used to live here is retired (audit 2026-12-12 DC1): it
crashed on manifest sources missing from ATTR and, fixed, would have dropped
attribution and level entries the bakes had added. catalog.json is tracked and
patched in place, one layer at a time (pipeline.upsert_layer / register_layer,
or a bake's own register step). Running this script refuses.
"""
import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent

# Public base URL of the R2 bucket
from pipeline import R2_PUBLIC as R2  # noqa: E402,F401  (bake_whole_layer reads bc.R2)
from tile_keys import keep_all_rebaked  # noqa: E402

# Level metadata. `path` is the R2 key prefix (also the upstream release path).
# `category` is the catalog facet (matches the home-page filter chips).
LEVELS = {
    'state':                  {'order': 1,  'plural': 'states',                                 'path': 'admin/states',          'category': 'boundaries'},
    'district':               {'order': 2,  'plural': 'districts',                              'path': 'admin/districts',       'category': 'boundaries'},
    'subdistrict':            {'order': 3,  'plural': 'subdistricts',                           'path': 'admin/subdistricts',    'category': 'boundaries'},
    'block':                  {'order': 4,  'plural': 'blocks',                                 'path': 'admin/blocks',          'category': 'boundaries'},
    'panchayat':              {'order': 5,  'plural': 'panchayats',                             'path': 'admin/panchayats',      'category': 'boundaries'},
    'village':                {'order': 6,  'plural': 'villages',                               'path': 'admin/villages',        'category': 'boundaries'},

    # Electoral
    'parliament_constituency': {'order': 10, 'plural': 'parliament constituencies',              'path': 'electoral/constituencies', 'category': 'people'},
    'assembly_constituency':  {'order': 11, 'plural': 'assembly constituencies',                'path': 'electoral/constituencies', 'category': 'people'},

    # Postal
    'pincode':                {'order': 20, 'plural': 'pin codes',                              'path': 'postal/boundaries',     'category': 'infrastructure'},

    # Environment
    'wildlife':               {'order': 30, 'plural': 'wildlife sanctuaries + national parks',  'path': 'environment/forests',         'category': 'environment'},
    'eco_zone':               {'order': 31, 'plural': 'eco-sensitive zones',                    'path': 'environment/forests',         'category': 'environment'},
    'forest':                 {'order': 32, 'plural': 'forest boundaries',                      'path': 'environment/forests',         'category': 'environment'},

    # Water (surface water, wetlands, basins, floods, irrigation)
    'ramsar':                 {'order': 33, 'plural': 'ramsar wetlands',                        'path': 'water/wetlands',              'category': 'water'},
    'wetland':                {'order': 34, 'plural': 'wetland boundaries',                    'path': 'water/wetlands',              'category': 'water'},
    'river_basin':            {'order': 35, 'plural': 'river basins',                           'path': 'water/hydro-boundaries',      'category': 'water'},
    'river_subbasin':         {'order': 36, 'plural': 'river sub-basins',                       'path': 'water/hydro-boundaries',      'category': 'water'},
    'river':                  {'order': 37, 'plural': 'rivers + streams',                       'path': 'water/rivers',                'category': 'water'},
    'flood_event':            {'order': 38, 'plural': 'historical flood polygons',              'path': 'environment/flood-inventory', 'category': 'water'},

    # Disaster risk
    'seismic_zone':           {'order': 45, 'plural': 'seismic zones',                           'path': 'environment/seismic',         'category': 'environment'},

    # Water infrastructure
    'dam':                    {'order': 46, 'plural': 'dams',                                    'path': 'water/irrigation',            'category': 'water'},
    'reservoir':              {'order': 47, 'plural': 'reservoirs',                               'path': 'water/waterbodies',           'category': 'water'},

    # Transport
    'airport':                {'order': 48, 'plural': 'airports',                                 'path': 'transport/airports',          'category': 'transport'},
    'national_highway':       {'order': 49, 'plural': 'national highways',                       'path': 'infra/national-highways',     'category': 'transport'},

    # Health
    'health_facility':        {'order': 50, 'plural': 'health facilities',                       'path': 'healthcare/facilities',       'category': 'health-edu'},

    # Weather
    'weather_station':        {'order': 51, 'plural': 'weather stations',                        'path': 'environment/weather',         'category': 'environment'},

    # Judiciary — dissolved from LGD states per jurisdiction mappings.
    'high_court':             {'order': 52, 'plural': 'high court jurisdictions',                'path': 'judiciary',             'category': 'people'},
    'ngt_zone':               {'order': 41, 'plural': 'NGT zonal benches',                      'path': 'judiciary',             'category': 'people'},
    'nclt_bench':             {'order': 42, 'plural': 'NCLT benches',                            'path': 'judiciary',             'category': 'people'},

    # Reference layers — base assets used across the platform AND useful
    # standalone (national outline, etc.).
    'country':                {'order': 0,  'plural': 'national boundary',                      'path': 'reference',             'category': 'boundaries'},
}

# Licences per upstream (yashveeeeeeer/india-geodata): states/districts are
# dual-licenced CC0-1.0 / CC-BY-4.0; sub-districts, blocks, villages are CC0-1.0.
LIC_STATE_DIST = 'CC0-1.0 / CC-BY-4.0'
LIC_BELOW = 'CC0-1.0'

# Per-source primary attribution
ATTR = {
    'LGD':           {'name': 'Local Government Directory',  'url': 'https://lgdirectory.gov.in/'},
    'SOI':           {'name': 'Survey of India',             'url': 'https://surveyofindia.gov.in/'},
    'Bhuvan':        {'name': 'NRSC/ISRO Bhuvan',            'url': 'https://bhuvanpanchayat.nrsc.gov.in/'},
    'PMGSY':         {'name': 'PMGSY (Rural Roads)',         'url': 'https://omms.nic.in/'},
    'geoBoundaries': {'name': 'geoBoundaries',               'url': 'https://www.geoboundaries.org/'},
    'data.gov.in':   {'name': 'Open Government Data (India)', 'url': 'https://data.gov.in/'},
    'GatiShakti':    {'name': 'PM GatiShakti',               'url': 'https://gis.pmgatishakti.gov.in/'},
    'Bharatmaps':    {'name': 'Bharatmaps (NIC)',            'url': 'https://bharatmaps.gov.in/'},
    'OpenCity':      {'name': 'OpenCity / Oorvani Foundation', 'url': 'https://data.opencity.in/'},
    'bharatviz':     {'name': 'bharatviz (Saket Choudhary)',  'url': 'https://bharatviz.org/'},
    'DataMeet':      {'name': 'DataMeet community',           'url': 'https://datameet.org/'},
    'datta07':       {'name': 'datta07/INDIAN-SHAPEFILES',    'url': 'https://github.com/datta07/INDIAN-SHAPEFILES'},
    # Patna wards: a user's cleanup of the datta07 file (Nov 2026), credited on the card.
    'Keswani': {'name': 'Jayesh Keswani (cleaned from datta07/INDIAN-SHAPEFILES)', 'url': 'https://github.com/datta07/INDIAN-SHAPEFILES'},
    'osm-in':        {'name': 'osm-in (community)',           'url': 'https://github.com/osm-in/mapbox-gl-styles'},
    'NIC-Health':    {'name': 'NIC HealthGIS',               'url': 'https://healthgis.nic.in/'},
    'CWC':           {'name': 'Central Water Commission (WRIS)', 'url': 'https://cwc.gov.in/en/water-resources-information-system-wris'},
    'IndiaFloodInventory': {'name': 'India Flood Inventory v3', 'url': 'https://github.com/yashveeeeeeer/india-geodata/releases/tag/environment/flood-inventory'},
    # Primary attribution row for selectively republished layers. Each ingested
    # layer's `attribution.primary` should still point at the actual upstream
    # (CWC, ISRO/VEDAS, PMGSY, SLUSI, etc.); the `notes` field calls out
    # ramSeraph as the compiler. This row exists so /about can link them
    # alongside OpenCity / DataMeet / datta07.
    'ramSeraph':     {'name': 'ramSeraph/indianopenmaps',     'url': 'https://github.com/ramSeraph/indianopenmaps'},
    # New primary upstream sources unlocked by the v2 ingest plan.
    'NHP':           {'name': 'National Health Portal (MoHFW)', 'url': 'https://www.data.gov.in/'},
    'UDISE':         {'name': 'UDISE+ (Ministry of Education), mapped by NCOG', 'url': 'https://udiseplus.gov.in/'},
    'FSI':           {'name': 'Forest Survey of India (MoEFCC)', 'url': 'https://fsi.nic.in/'},
    'Parivesh':      {'name': 'PARIVESH (MoEFCC)', 'url': 'https://parivesh.nic.in/'},
    'APSAC':         {'name': 'Andhra Pradesh Space Applications Centre', 'url': 'https://apsac.ap.gov.in/'},
    'Bhugoal':       {'name': 'i-Bhugoal (Government of Bihar)', 'url': 'https://gis.bih.nic.in/'},
    'GSDL':          {'name': 'Geospatial Delhi Limited', 'url': 'https://gsdl.org.in/'},
    'NCSCM':         {'name': 'National Centre for Sustainable Coastal Management (MoEFCC)', 'url': 'https://czmp.ncscm.res.in/'},
    'TNGIS':         {'name': 'TNGIS (Government of Tamil Nadu)', 'url': 'https://tngis.tn.gov.in/'},
    'TGRAC':         {'name': 'Telangana Remote Sensing Applications Centre', 'url': 'https://tgrac.telangana.gov.in/'},
    'NCOG':          {'name': 'National Centre of Geo-informatics (BISAG-N)', 'url': 'https://ncog.gov.in/'},
    'AmritSarovar':  {'name': 'Mission Amrit Sarovar (MoRD)', 'url': 'https://amritsarovar.gov.in/'},
    'JJM':           {'name': 'Jal Jeevan Mission (Ministry of Jal Shakti)', 'url': 'https://jaljeevanmission.gov.in/'},
    'MoRD':          {'name': 'Ministry of Rural Development (MGNREGA), via data.gov.in', 'url': 'https://www.data.gov.in/'},
    'SBM':           {'name': 'Swachh Bharat Mission (Urban), MoHUA', 'url': 'https://sbmurban.org/'},
    'WBAMRUT':       {'name': 'West Bengal AMRUT (Nagar GIS Pariseva)', 'url': 'https://nagargispariseva.wb.gov.in/'},
    'IRGIS':         {'name': 'Indian Railways GIS portal (CRIS)', 'url': 'https://irgeoportal.gov.in/'},
    # bake_ir_stations_merged.py: bharatlas's merge of CRIS (via GatiShakti + IRGIS) and Wikidata.
    'bharatlas (CRIS, PM GatiShakti, Wikidata)': {'name': 'Indian Railways (CRIS), via PM GatiShakti and the IR GIS portal; Wikidata', 'url': 'https://irgeoportal.gov.in/'},
    'VEDAS':         {'name': 'ISRO VEDAS Energymap',         'url': 'https://vedas.sac.gov.in/energymap/'},
    'SLUSI':         {'name': 'SLUSI (Soil & Land Use Survey of India)', 'url': 'https://slusi.dacnet.nic.in/'},
    # Wave 2 — natural disasters.
    'NDEM':          {'name': 'National Database for Emergency Management (NRSC)', 'url': 'https://ndem.nrsc.gov.in/'},
    'NGDR':          {'name': 'National Geoscience Data Repository (GSI Bhukosh)', 'url': 'https://bhukosh.gsi.gov.in/'},
    'GSI':           {'name': 'Geological Survey of India',   'url': 'https://gsi.gov.in/'},
    # Wave 3 — POIs / general-utility.
    'Overture':      {'name': 'Overture Maps Foundation',     'url': 'https://overturemaps.org/'},
    # v3 — CoRE Stack republished layers. attribution.primary points at the
    # original authority; CoRE Stack is credited in each layer's `notes`, the
    # README and /about (same pattern as ramSeraph above).
    'CGWB':          {'name': 'Central Ground Water Board',   'url': 'https://cgwb.gov.in/'},
    'NBSS':          {'name': 'ICAR-NBSS&LUP',                'url': 'https://www.nbsslup.in/'},
    'PlanningCommission': {'name': 'Planning Commission of India', 'url': 'https://niti.gov.in/'},
    'WII':           {'name': 'Wildlife Institute of India',  'url': 'https://wii.gov.in/'},
    'CoREStack':     {'name': 'CoRE Stack',                   'url': 'https://core-stack.org/'},
    # Minor Irrigation Census counts (data.gov.in, GODL-India), summed to
    # districts by Land Ledger (credited in the layer's notes).
    'MIWing':        {'name': 'Minor Irrigation (Statistics) Wing, Ministry of Jal Shakti', 'url': 'https://mowr.nic.in/irrigationcensus/'},
    # Standardised ULB income statements; the site states no licence, treated as GODL-India.
    'CityFinance':   {'name': 'CityFinance.in, Ministry of Housing and Urban Affairs', 'url': 'https://cityfinance.in/'},
}
PUBLISHER = {
    'name': 'yashveeeeeeer/india-geodata',
    'url': 'https://github.com/yashveeeeeeer/india-geodata',
}

# Sources whose files are republished via the yashveeeeeeer/india-geodata
# release archive (so PUBLISHER + UPSTREAM_BASE apply). Other curated sources
# (bharatviz, OpenCity, ramSeraph, etc.) are pulled direct from origin or from
# their own GitHub releases — their entries should not carry the yashveer
# attribution or upstream_url.
YASHVEER_HOSTED = {'LGD', 'SOI', 'Bhuvan', 'PMGSY', 'GatiShakti', 'Bharatmaps', 'CWC', 'IndiaFloodInventory', 'data.gov.in', 'NIC-Health'}

# Where to re-fetch each upstream file from. Path under the release base URL.
# Kept here so the source registry travels with the catalog and a single
# `scripts/refresh.sh` can drive re-pulls without grepping shell scripts.
UPSTREAM_BASE = 'https://github.com/yashveeeeeeer/india-geodata/releases/download'

# Categories drive the home-page filter chips and the /submit dropdown.
# Order here is the order the chips render in. Keep in sync with
# web/submit.template.html and the /about page copy.
CATEGORIES = {
    'boundaries': 'Boundaries',
    'city-wards': 'City wards',
    'people': 'People & places',
    'environment': 'Environment',
    'water': 'Water',
    'agriculture': 'Agriculture & land use',
    'transport': 'Transport & mobility',
    'infrastructure': 'Infrastructure & utilities',
    'culture': 'Culture & heritage',
    'health-edu': 'Health & education',
    'economy': 'Economy & finance',
    'other': 'Other',
}

# (id, level, source, parquet, pmtiles, rows, licence, notes)
LAYERS = [
    ('lgd_states',         'state',       'LGD',    'LGD_States.parquet',         'LGD_States.pmtiles',         36,      LIC_STATE_DIST, 'Authoritative state and Union Territory boundaries from India\'s Local Government Directory (LGD). 36 polygons with the full LGD code chain, enabling joins with district, subdistrict, block and village layers.'),
    ('soi_states',         'state',       'SOI',    'SOI_States.parquet',         'SOI_States.pmtiles',          40,      LIC_STATE_DIST, 'Survey of India derivative.'),
    ('bhuvan_states',      'state',       'Bhuvan', 'bhuvan_states.parquet',      'bhuvan_states.pmtiles',       37,      LIC_STATE_DIST, 'NRSC/ISRO Bhuvan. Own codes, not LGD.'),

    # lgd_districts: baked by bake_lgd_districts.py from NIC's current map; carried forward (carry_forward_unbuilt)
    ('soi_districts',      'district',    'SOI',    'SOI_Districts.parquet',      'SOI_Districts.pmtiles',       742,     LIC_STATE_DIST, 'SoI derivative. Partial LGD codes.'),
    ('bhuvan_districts',   'district',    'Bhuvan', 'bhuvan_districts.parquet',   'bhuvan_districts.pmtiles',    663,     LIC_STATE_DIST, 'Bhuvan. Under-counts vs LGD in some states.'),

    ('lgd_subdistricts',   'subdistrict', 'LGD',    'LGD_Subdistricts.parquet',   'LGD_Subdistricts.pmtiles',   6471,    LIC_BELOW,      'All subdistricts (tehsil / taluk / mandal) in India from the Local Government Directory (LGD). 6,471 polygons with the full LGD code chain for joining to districts, states, and finer admin levels (blocks, villages).'),
    ('soi_subdistricts',   'subdistrict', 'SOI',    'SOI_Subdistricts.parquet',   'SOI_Subdistricts.pmtiles',    4723,    LIC_BELOW,      'SoI tehsils. Partial codes.'),

    ('lgd_blocks',         'block',       'LGD',    'LGD_Blocks.parquet',         'LGD_Blocks.pmtiles',         7146,    LIC_BELOW,      'Community-development blocks across India from the Local Government Directory (LGD). 7,146 polygons with the full LGD code chain joining to subdistricts, districts and states.'),
    ('bhuvan_blocks',      'block',       'Bhuvan', 'bhuvan_blocks.parquet',      'bhuvan_blocks.pmtiles',       6393,    LIC_BELOW,      'Bhuvan. Predates recent re-divisions in several states.'),
    ('pmgsy_blocks',       'block',       'PMGSY',  'PMGSY_Blocks.parquet',       'PMGSY_Blocks.pmtiles',        6637,    LIC_BELOW,      'PMGSY rural roads blocks. Block + district + state names joined from PMGSY_Masterdata (99% coverage).'),

    ('lgd_panchayats',     'panchayat',   'LGD',    'LGD_panchayats.parquet',     'LGD_Panchayats.pmtiles',     319287,  LIC_BELOW,      'Authoritative. 319k gram-panchayat polygons. Use vector tiles to render at zoom.'),

    ('lgd_villages',       'village',     'LGD',    'LGD_Villages.parquet',       'LGD_Villages.pmtiles',       584615,  LIC_BELOW,      'Authoritative. 584k polygons. Use vector tiles to render.'),
    ('soi_village_points', 'village',     'SOI',    'SOI_VILLAGE_POINT.parquet',  'SOI_VILLAGE_POINT.pmtiles',   576430,  LIC_BELOW,      'SoI village centroids (point geometry). 5.76 lakh point features. Coverage is dense in southern + western states and sparse in UP, Bihar, Jharkhand and several NE states (SoI source limitation, not a rendering issue).'),

    # Electoral
    ('lgd_parliament',     'parliament_constituency', 'LGD', 'LGD_Parliament_Constituencies.parquet', 'LGD_Parliament_Constituencies.pmtiles', 543,  LIC_BELOW, 'Lok Sabha constituencies — 543 polygons covering the entire country. Latest delimitation.'),
    ('lgd_assembly',       'assembly_constituency',   'LGD', 'LGD_Assembly_Constituencies.parquet',   'LGD_Assembly_Constituencies.pmtiles',   4177, LIC_BELOW, 'State legislative assembly constituencies. Polygons keyed by ST_CODE.'),

    # Postal
    ('datagov_pincodes',   'pincode',     'data.gov.in', 'Datagov_Pincode_Boundaries.parquet', 'Datagov_Pincode_Boundaries.pmtiles', 19312, 'GODL-India', "India Post delivery post office pincode boundaries from data.gov.in (May 2025). 19,312 polygons covering delivery PO service areas. Compare with bharatviz's 63,864 finer polygons. Neither is officially surveyed; both are Voronoi approximations from post office point locations."),
    ('bharatviz_pincodes', 'pincode',     'bharatviz', 'bharatviz_pincodes.parquet', 'bharatviz_pincodes.pmtiles',  63864,   'MIT',          'India Post pincode boundary polygons (simplified). 63,864 polygons. © 2025 Saket Choudhary, MIT-licensed via bharatviz.org. Source: bharatviz.org/India_pincodes_simplified.geojson; code repo github.com/saketlab/bharatviz.'),

    # Environment
    ('gs_wildlife',        'wildlife',    'GatiShakti', 'GatiShakti_Wildlife_Sanctuaries_and_National_Parks.parquet', 'GatiShakti_Wildlife_Sanctuaries_and_National_Parks.pmtiles', 665, LIC_BELOW, 'Wildlife sanctuaries + national parks. Source via PM GatiShakti GIS portal.'),
    ('bm_eco_zones',       'eco_zone',    'Bharatmaps', 'Bharatmaps_Parivesh_Eco_Sensitive_Zones.parquet',           'Bharatmaps_Parivesh_Eco_Sensitive_Zones.pmtiles',           249, LIC_BELOW, 'Eco-sensitive zone boundaries from MoEFCC Parivesh. Sourced via Bharatmaps.'),

    # Environment + water (added 2026-05): Ramsar sites, full wetland inventory,
    # river basins, sub-basins, river network, SOI forests. All yashveer-hosted
    # under CC0; same fetch/upload/bake pipeline as the curated admin layers.
    ('soi_forests',        'forest',         'SOI',        'SOI_Forests.parquet',                                'SOI_Forests.pmtiles',                                57963,  LIC_BELOW, 'Forest boundary polygons from Survey of India topographic maps. Includes reserved + protected + unclassed forests.'),
    ('bp_ramsar',          'ramsar',         'Bharatmaps', 'Bharatmaps_Parivesh_Ramsar_Wetlands.parquet',        'Bharatmaps_Parivesh_Ramsar_Wetlands.pmtiles',        99,     LIC_BELOW, "India's Ramsar Convention wetland sites of international importance, sourced via Bharatmaps Parivesh."),
    ('bp_wetlands',        'wetland',        'Bharatmaps', 'Bharatmaps_Parivesh_Wetland_Boundaries.parquet',     'Bharatmaps_Parivesh_Wetland_Boundaries.pmtiles',     207483, LIC_BELOW, 'All wetland boundary polygons notified under MoEFCC Wetland Rules 2017. Sourced via Bharatmaps Parivesh.'),
    ('wris_basin',         'river_basin',    'CWC',        'WRIS_Basin.parquet',                                 'WRIS_Basin.pmtiles',                                 25,     LIC_BELOW, "India's major river basin polygons from the Central Water Commission Water Resources Information System (WRIS)."),
    ('wris_subbasin',      'river_subbasin', 'CWC',        'WRIS_SubBasin.parquet',                              'WRIS_SubBasin.pmtiles',                              99,     LIC_BELOW, 'River sub-basin polygons (one tier under basins) from CWC WRIS.'),
    ('wris_rivers',        'river',          'CWC',        'WRIS_Rivers.parquet',                                'WRIS_Rivers.pmtiles',                                30546,  LIC_BELOW, "India's river network from CWC WRIS — line geometry for streams and rivers."),

    # Disaster risk + weather
    ('seismic_zones',      'seismic_zone',   'data.gov.in', 'Seismic_Zones.parquet',                              'Seismic_Zones.pmtiles',                              173,    'GODL-India', 'BIS IS 1893:2016 seismic risk zones II-V. 173 polygons covering all of India. Use for earthquake hazard mapping.'),

    # Water infrastructure (complements basins + rivers)
    ('bm_dams',            'dam',            'Bharatmaps', 'Bharatmaps_Dams.parquet',                              'Bharatmaps_Dams.pmtiles',                            5608,   LIC_BELOW, 'Dam point locations across India from Bharatmaps.'),
    ('wris_dams',          'dam',            'CWC',        'WRIS_Dams.parquet',                                    'WRIS_Dams.pmtiles',                                  5600,   LIC_BELOW, 'Dam point locations from CWC WRIS. Compare with Bharatmaps dams for cross-source coverage.'),
    ('wris_reservoirs',    'reservoir',      'CWC',        'WRIS_Reservoirs.parquet',                               'WRIS_Reservoirs.pmtiles',                            6141,   LIC_BELOW, 'Reservoir polygons from CWC WRIS. Complements the river basin and river network layers.'),

    # Transport
    ('gs_highways',        'national_highway', 'GatiShakti', 'GatiShakti_MORTH_National_Highways.parquet',          'GatiShakti_MORTH_National_Highways.pmtiles',          10317,  LIC_BELOW, 'National highway centerlines from Ministry of Road Transport and Highways via PM GatiShakti. 10,317 line segments.'),

    # Health
    ('nic_health',         'health_facility', 'NIC-Health', 'INDIA_HEALTH_FACILITIES_NIC.parquet',                  'INDIA_HEALTH_FACILITIES_NIC.pmtiles',                147957, 'GODL-India', 'Primary Health Centres, Community Health Centres, sub-centres, and district hospitals from NIC HealthGIS. 147,957 point features across India.'),
]


# ──────────────────────────────────────────────────────────────────────────
# Externally-ingested layers (ingest_external.py, ingest_ramseraph.py and
# some bakes record a row in scripts/external-ingested.json); their rows join
# LEVELS + LAYERS here, for bake_whole_layer.curated_layers.
# ──────────────────────────────────────────────────────────────────────────
EXTERNAL_MANIFEST = ROOT / 'scripts' / 'external-ingested.json'
# layer_id -> provenance override (optional). Layers are 'curated' unless the
# manifest says otherwise, e.g. 'modelled' for a model-derived product.
EXTERNAL_PROVENANCE: dict[str, str] = {}

if EXTERNAL_MANIFEST.exists():
    _external = json.loads(EXTERNAL_MANIFEST.read_text())
    # Stable order: respect the manifest insertion order; assign numeric
    # `order` from a fixed base so external layers fall after the hardcoded
    # ones in LEVEL_ORDER iteration.
    for idx, x in enumerate(_external, start=100):
        lvl = x['level']
        if lvl in LEVELS:
            # External level id collides with a hardcoded one — keep the
            # hardcoded definition, let LAYERS pick this up as a duplicate
            # source for the same level.
            pass
        else:
            LEVELS[lvl] = {
                'order': idx,
                'plural': x['id'].replace('_', ' '),
                'path': x['r2_prefix'],
                'category': x['category'],
            }
        LAYERS.append((
            x['id'], x['level'], x['source'],
            x['parquet_file'], x['pmtiles_file'],
            x['features'], LIC_BELOW if x['license'] == 'CC0-1.0' else x['license'],
            x['description'],
        ))
        if x.get('provenance'):
            EXTERNAL_PROVENANCE[x['id']] = x['provenance']


def provenance_for(layer_id: str) -> str:
    return EXTERNAL_PROVENANCE.get(layer_id, 'curated')


def unless_refreshed(layer: dict, prev: dict | None) -> dict:
    """The previous entry when refresh_geoboundaries.py republished the layer (a versioned GeoJSON key) from a newer
    geoBoundaries build than the pinned commit this build reads; otherwise `layer`."""
    url = ((prev or {}).get('geojson') or {}).get('url') or ''
    return prev if re.search(r'\.[0-9a-f]{8}\.geojson$', url) else layer


def carry_forward_from_prev(layer: dict, prev_layers: dict[str, dict]) -> None:
    """Fill in null bytes, missing baked downloads, and null fetched_at
    from the previous catalog.json entry for the same layer id. This makes
    rebuild idempotent even when local baked files have been deleted."""
    prev = prev_layers.get(layer['id'])
    if not prev:
        return
    # Tiles and parquet bharatlas rebaked (versioned keys) win over the upstream-named
    # key this build templates (old keys stay on R2; r2_prune.py prunes old tiles only).
    keep_all_rebaked(layer, prev)
    if layer.get('parquet') and layer['parquet'].get('bytes') is None:
        layer['parquet']['bytes'] = (prev.get('parquet') or {}).get('bytes')
    if layer.get('pmtiles') and layer['pmtiles'].get('bytes') is None:
        layer['pmtiles']['bytes'] = (prev.get('pmtiles') or {}).get('bytes')
    # Preserve upstream_url from prev. yashveer-hosted layers regenerate to the
    # same string; ramSeraph-republished layers (ingest_ramseraph.py) would
    # otherwise be re-templated to yashveer's base on rebuild and break.
    for fmt in ('parquet', 'pmtiles'):
        prev_fmt = prev.get(fmt)
        if layer.get(fmt) and prev_fmt and prev_fmt.get('upstream_url'):
            layer[fmt]['upstream_url'] = prev_fmt['upstream_url']
    for fmt in ('geojson', 'kml', 'shapefile'):
        if not layer.get(fmt) and prev.get(fmt):
            layer[fmt] = prev[fmt]
    if not layer.get('fetched_at') and prev.get('fetched_at'):
        layer['fetched_at'] = prev['fetched_at']
    if not layer.get('tags') and prev.get('tags'):
        layer['tags'] = prev['tags']
    if not layer.get('choropleth') and prev.get('choropleth'):
        layer['choropleth'] = prev['choropleth']


def carry_forward_unbuilt(layers: list[dict], prev_layers: dict[str, dict]) -> list[dict]:
    """Append any previous-catalog layer this build didn't produce, so a full
    rebuild from curated sources never drops entries written directly to
    catalog.json -- above all community submissions (c_<id>, provenance:
    'community') baked by bake_community.py, plus bake_judiciary.py and similar
    one-offs. Freshly-built layers win for ids they produced (prev is only a
    fallback). Mutates and returns `layers`. Pinned by
    test_build_catalog_community.py."""
    built_ids = {l['id'] for l in layers}
    for pid, prev in prev_layers.items():
        if pid not in built_ids:
            layers.append(prev)
    return layers


if __name__ == '__main__':
    print('build_catalog.py no longer rebuilds catalog.json: patch catalog.json in place, one layer at a time '
          "(pipeline.upsert_layer / register_layer, or the bake's own register step).", file=sys.stderr)
    sys.exit(2)
