#!/usr/bin/env python3
"""
Ingest pre-baked layers from ramSeraph GitHub releases into the bharatlas
catalog.

Unlike scripts/ingest_external.py (which re-bakes parquet+pmtiles from KML
or GeoJSON sources via tippecanoe + duckdb-spatial), ramSeraph publishes
ready-to-use parquet and pmtiles in GitHub release assets. This script:

  1. Downloads the parquet + pmtiles from the release URL
  2. Re-bakes the parquet to flatten ramSeraph's `bbox` STRUCT column into
     flat top-level xmin/ymin/xmax/ymax columns so the catalog's bbox-based
     centroid logic (web/functions/lib/parquet-query.ts FIX #3) works
     unchanged for these layers
  3. Counts features for the catalog card
  4. Uploads every file to R2 (geodata-data bucket) under
     r2_prefix/<name>.<md5[:8]>.<ext> (content-versioned, never overwriting:
     R2 objects are served immutable); a layer in rebake_point_reads.PLAN is
     first laid out for point reads
  5. Records it in scripts/external-ingested.json
  6. Patches catalog.json in place (so the layer is live without a rebuild
     — per the patch-catalog-not-rebuild rule)

Run:
    pip install boto3 duckdb requests
    set -a; source web/.dev.vars; set +a   # CLOUDFLARE_ACCOUNT_ID + R2 keys
    python3 scripts/ingest_ramseraph.py vedas_power_plants  # one layer
    python3 scripts/ingest_ramseraph.py vedas               # category prefix
    python3 scripts/ingest_ramseraph.py                     # all layers
    python3 scripts/ingest_ramseraph.py sbm --no-upload     # build locally, touch nothing live
    python3 scripts/ingest_ramseraph.py --max-minutes 120   # stop cleanly between layers (default 300)

Idempotent: unchanged files keep their versioned key and skip the upload (md5);
manifest and catalog merges are id-keyed.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
import licence_watch  # noqa: E402
import bake_location_check as location_check  # noqa: E402
from rebake_point_reads import laid_out  # noqa: E402
from tile_keys import is_rebaked, keep_all_rebaked, versioned_key  # noqa: E402

# Re-exported: other scripts import these names from here (use pipeline directly in new code).
from pipeline import (  # noqa: E402,F401
    BUCKET,
    CONTENT_TYPES,
    DBF_MAX_BYTES,
    OGR_ENV,
    R2_PUBLIC,
    WHOLE_LAYER_MAX_MB,
    file_md5,
    r2_client,
    r2_upload,
    rebake_flatten_bbox,
    row_group_size_for,
    slug,
    write_split_shapefiles,
    work_dir,
)

ROOT = Path(__file__).resolve().parent.parent
# Downloads and bakes are cached here (RAMSERAPH_WORK overrides); created by
# ingest(), not at import.
WORK = work_dir('ramseraph', 'RAMSERAPH_WORK', legacy='/tmp/ramseraph')


@dataclass
class Dataset:
    id: str                 # catalog id (snake_case, unique)
    name: str               # display label on the home card
    level: str              # one per layer
    category: str           # boundaries|environment|agriculture|transport|infrastructure|...
    source: str             # primary source key in build_catalog.py ATTR
    description: str        # one-liner for the card
    unit: str               # 'power plants', 'lakes', 'roads', etc.
    license: str            # SPDX-like; must be in OPEN_LICENCES
    r2_prefix: str          # path under R2 bucket
    parquet_url: str        # ramSeraph release asset URL
    pmtiles_url: str        # ramSeraph release asset URL
    source_url: str         # canonical upstream link
    source_org: str         # primary attribution org (e.g. 'ISRO VEDAS Energymap')
    notes: str              # mentions ramSeraph as compiler
    bake_all_formats: bool = False  # bake geojson/kml/shapefile even above WHOLE_LAYER_MAX_MB
    kml_name_field: str = ''        # column that names each KML Placemark (map labels)
    shp_split_by: str = ''          # one shapefile per value of this column (keeps each .dbf < 2 GB)


# ─────────────────────────────────────────────────────────────────────
# v2 ingest plan (project_candidate_layers_ingest memory):
#   PMGSY (1) → WRIS (2) → SLUSI (3) → VEDAS power (4)
# Starting with VEDAS power plants as the smallest proof point (~30 KB).
# ─────────────────────────────────────────────────────────────────────

POWER_BASE = 'https://github.com/ramSeraph/indian_power_infra/releases/download/power-sources'
POWER_LINES_BASE = 'https://github.com/ramSeraph/indian_power_infra/releases/download/power-lines'
WATER_WB_BASE = 'https://github.com/ramSeraph/indian_water_features/releases/download/waterbodies'
WATER_RIVERS_BASE = 'https://github.com/ramSeraph/indian_water_features/releases/download/rivers'
WATER_HYDRO_BASE = 'https://github.com/ramSeraph/indian_water_features/releases/download/hydro-boundaries'
LAND_SOIL_BASE = 'https://github.com/ramSeraph/indian_land_features/releases/download/soil-health'
PMGSY_ROADS_BASE = 'https://github.com/ramSeraph/indian_transport/releases/download/pmgsy-roads'
PMGSY_HAB_BASE = 'https://github.com/ramSeraph/indian_admin_boundaries/releases/download/habitations'
ND_FLOODS_BASE = 'https://github.com/ramSeraph/india_natural_disasters/releases/download/floods'
ND_LANDSLIDES_BASE = 'https://github.com/ramSeraph/india_natural_disasters/releases/download/landslides'
ND_EARTHQUAKES_BASE = 'https://github.com/ramSeraph/india_natural_disasters/releases/download/earthquakes'
ND_CYCLONES_BASE = 'https://github.com/ramSeraph/india_natural_disasters/releases/download/cyclones'

RAMSERAPH_NOTE = (
    'Pre-baked parquet + pmtiles compiled by ramSeraph/indianopenmaps '
    '(DataMeet community) from {src}.'
)


SBM_URBAN_BASE = 'https://github.com/ramSeraph/indian_admin_boundaries/releases/download/urban'
SBM_NOTE = RAMSERAPH_NOTE.format(src='Swachh Bharat Mission (Urban) GIS') + (
    ' Licence: CC0 1.0 from the compiler (the government source states none);'
    ' credit DataMeet and Swachh Bharat Mission (Urban). Records span Oct 2021 to Jan 2025.'
)

FAC_HEALTH_BASE = 'https://github.com/ramSeraph/indian_facilities/releases/download/health'
FAC_EDU_BASE = 'https://github.com/ramSeraph/indian_facilities/releases/download/education'

RS = 'https://github.com/ramSeraph'


_REGISTRY = licence_watch.load_registry()


def republished(id: str, name: str, category: str, source: str, release: str, file: str,
                description: str, unit: str, source_url: str, source_org: str,
                kml_name_field: str, r2_prefix: str, **kw) -> Dataset:
    """A government layer republished under bharatlas's sources policy (B):
    the publisher states no open licence, so the compiler's CC0 applies and
    the publisher is credited. `release` is '<repo>/<tag>' under ramSeraph."""
    base = f'{RS}/{release.split("/")[0]}/releases/download/{release.split("/")[1]}/{file}'
    licence = licence_watch.labels_of(id, _REGISTRY).get('licence')
    if licence:   # the publisher's reviewed terms (licence-terms.json) set the licence
        nc = ', non-commercial only' if licence_watch.labels_of(id, _REGISTRY).get('non_commercial') else ''
        terms = f" Used under the publisher's terms ({licence}{nc}), credited as the publisher asks."
    else:
        licence = 'CC0-1.0'
        terms = (' The publisher states no open licence; republished with credit under'
                 ' bharatlas.com/about#sources-and-licensing (CC0 1.0 from the compiler).')
    return Dataset(
        id=id, name=name, level=id, category=category, source=source, description=description,
        unit=unit, license=licence, r2_prefix=r2_prefix,
        parquet_url=f'{base}.parquet', pmtiles_url=f'{base}.pmtiles',
        source_url=source_url, source_org=source_org,
        notes=RAMSERAPH_NOTE.format(src=source_org) + terms,
        bake_all_formats=True, kml_name_field=kml_name_field, **kw)


DATASETS: list[Dataset] = [
    # ── 1. PMGSY (transport / settlements) ─────────────────────────────
    Dataset(
        id='pmgsy_roads',
        name='Rural roads (PMGSY 2024)',
        level='pmgsy_roads',
        category='transport',
        source='PMGSY',
        description='Pan-India rural road network built or in progress under PMGSY-I/II/III. Complements national highways.',
        unit='road segments',
        license='GODL-India',
        r2_prefix='transport/pmgsy-roads',
        parquet_url=f'{PMGSY_ROADS_BASE}/pmgsy_roads.parquet',
        pmtiles_url=f'{PMGSY_ROADS_BASE}/pmgsy_roads.pmtiles',
        source_url='https://omms.nic.in/',
        source_org='PMGSY GeoSadak (Ministry of Rural Development)',
        notes=RAMSERAPH_NOTE.format(src='PMGSY GeoSadak / OMMS'),
    ),
    Dataset(
        id='pmgsy_habitations',
        name='Rural habitations (PMGSY 2024)',
        level='pmgsy_habitations',
        category='boundaries',
        source='PMGSY',
        description='Point locations of rural habitations registered under PMGSY. Finer than village polygons; finer than the LGD village hierarchy.',
        unit='habitations',
        license='GODL-India',
        r2_prefix='boundaries/pmgsy-habitations',
        parquet_url=f'{PMGSY_HAB_BASE}/PMGSY_Habitations.parquet',
        pmtiles_url=f'{PMGSY_HAB_BASE}/PMGSY_Habitations.pmtiles',
        source_url='https://omms.nic.in/',
        source_org='PMGSY GeoSadak (Ministry of Rural Development)',
        notes=RAMSERAPH_NOTE.format(src='PMGSY GeoSadak / OMMS') + ' Updated 20 Oct 2024.',
    ),

    # ── 2. WRIS water family (environment) ─────────────────────────────
    Dataset(
        id='wris_lakes',
        name='Lakes (WRIS 2024)',
        level='wris_lakes',
        category='environment',
        source='CWC',
        description='Lake polygons across India from the Central Water Commission Water Resources Information System.',
        unit='lakes',
        license='CC0-1.0',
        r2_prefix='environment/wris-lakes',
        parquet_url=f'{WATER_WB_BASE}/WRIS_Lakes.parquet',
        pmtiles_url=f'{WATER_WB_BASE}/WRIS_Lakes.pmtiles',
        source_url='https://indiawris.gov.in/',
        source_org='Central Water Commission (WRIS)',
        notes=RAMSERAPH_NOTE.format(src='CWC WRIS lakes layer'),
    ),
    Dataset(
        id='wris_waterbodies',
        name='Waterbodies (WRIS 2024)',
        level='wris_waterbodies',
        category='environment',
        source='CWC',
        description='Surface waterbody polygons from CWC WRIS — covers ponds, tanks, reservoirs and natural waterbodies beyond named lakes.',
        unit='waterbodies',
        license='CC0-1.0',
        r2_prefix='environment/wris-waterbodies',
        parquet_url=f'{WATER_WB_BASE}/WRIS_Waterbodies.parquet',
        pmtiles_url=f'{WATER_WB_BASE}/WRIS_Waterbodies.pmtiles',
        source_url='https://indiawris.gov.in/',
        source_org='Central Water Commission (WRIS)',
        notes=RAMSERAPH_NOTE.format(src='CWC WRIS waterbodies layer'),
    ),
    Dataset(
        id='wris_river_polygons',
        name='River polygons (WRIS 2024)',
        level='wris_river_polygons',
        category='environment',
        source='CWC',
        description='Rivers as polygon geometry from CWC WRIS — complements the existing line-geometry river network for area-based queries.',
        unit='river polygons',
        license='CC0-1.0',
        r2_prefix='environment/wris-river-polygons',
        parquet_url=f'{WATER_RIVERS_BASE}/WRIS_River_Polygons.parquet',
        pmtiles_url=f'{WATER_RIVERS_BASE}/WRIS_River_Polygons.pmtiles',
        source_url='https://indiawris.gov.in/',
        source_org='Central Water Commission (WRIS)',
        notes=RAMSERAPH_NOTE.format(src='CWC WRIS river polygons layer'),
    ),
    Dataset(
        id='wris_watersheds',
        name='Watersheds (WRIS 2024)',
        level='wris_watersheds',
        category='environment',
        source='CWC',
        description='Watershed boundary polygons from CWC WRIS — the tier below sub-basin in the hydrology hierarchy.',
        unit='watersheds',
        license='CC0-1.0',
        r2_prefix='environment/wris-watersheds',
        parquet_url=f'{WATER_HYDRO_BASE}/WRIS_Watershed.parquet',
        pmtiles_url=f'{WATER_HYDRO_BASE}/WRIS_Watershed.pmtiles',
        source_url='https://indiawris.gov.in/',
        source_org='Central Water Commission (WRIS)',
        notes=RAMSERAPH_NOTE.format(src='CWC WRIS watersheds layer'),
    ),

    # ── 3. SLUSI (environment / agriculture) ───────────────────────────
    Dataset(
        id='slusi_micro_watersheds',
        name='Micro-watersheds (SLUSI)',
        level='slusi_micro_watersheds',
        category='environment',
        source='SLUSI',
        description='Micro-watershed boundary polygons across India from the Soil and Land Use Survey of India — the finest watershed delineation in the hydrology hierarchy.',
        unit='micro-watersheds',
        license='CC0-1.0',
        r2_prefix='environment/slusi-micro-watersheds',
        parquet_url=f'{WATER_HYDRO_BASE}/SLUSI_MicroWatersheds.parquet',
        pmtiles_url=f'{WATER_HYDRO_BASE}/SLUSI_MicroWatersheds.pmtiles',
        source_url='https://slusi.dacnet.nic.in/',
        source_org='SLUSI (Soil & Land Use Survey of India)',
        notes=RAMSERAPH_NOTE.format(src='SLUSI hydro boundaries'),
    ),
    Dataset(
        id='slusi_soil_health',
        name='Soil health (SLUSI 2020-23 snapshot)',
        level='slusi_soil_health',
        category='agriculture',
        source='SLUSI',
        description=("Soil test results for land parcels from SLUSI's Soil Health Card programme: nitrogen, phosphorus, potassium, "
                     'pH, EC, organic carbon and micronutrients, one row per tested parcel. Vintage snapshot; the upstream '
                     'refresh cadence is multi-year.'),
        unit='soil polygons',
        license='CC0-1.0',
        r2_prefix='agriculture/slusi-soil-health',
        parquet_url=f'{LAND_SOIL_BASE}/SLUSI_SHC.parquet',
        # SLUSI soil pmtiles is 1.77 GB — defer to a follow-up; ship parquet
        # only first so the layer's filter + download surface is live without
        # bloating the home map. Set pmtiles_url='' to opt out.
        pmtiles_url='',
        source_url='https://slusi.dacnet.nic.in/',
        source_org='SLUSI (Soil & Land Use Survey of India)',
        notes=RAMSERAPH_NOTE.format(src='SLUSI Soil Health Card layer') + ' Parquet-only; pmtiles deferred (1.77 GB; oversized for the viewer).',
    ),

    # ── 4. VEDAS power family (infrastructure) ─────────────────────────
    Dataset(
        id='vedas_power_plants',
        name='Power plants (VEDAS 2023)',
        level='vedas_power_plants',
        category='infrastructure',
        source='VEDAS',
        description='Coal, hydro, gas, small hydro, diesel and pumped-storage power plants across India, with installed capacity. No nuclear, solar or wind plants are in this list.',
        unit='power plants',
        license='CC0-1.0',
        r2_prefix='infra/vedas-power-plants',
        parquet_url=f'{POWER_BASE}/Vedas_Power_Plants.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Power_Plants.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    Dataset(
        id='vedas_transmission_lines',
        name='Power transmission lines (VEDAS)',
        level='vedas_transmission_lines',
        category='infrastructure',
        source='VEDAS',
        # VEDAS transmission lines specifically carry ODbL not CC0 per the
        # release body — likely OSM-derived. Surface that distinction.
        description='High-voltage transmission line geometry across India. Licence differs from the rest of the VEDAS family — ODbL because the source is OSM-derived.',
        unit='transmission line segments',
        license='ODbL-1.0',
        r2_prefix='infra/vedas-transmission-lines',
        parquet_url=f'{POWER_LINES_BASE}/Vedas_Power_Transmission_Lines.parquet',
        pmtiles_url=f'{POWER_LINES_BASE}/Vedas_Power_Transmission_Lines.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap (OSM-derived)',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap (transmission lines)') + ' OSM-derived per release body — ODbL applies.',
    ),
    Dataset(
        id='vedas_oil_refineries',
        name='Oil refineries (VEDAS)',
        level='vedas_oil_refineries',
        category='infrastructure',
        source='VEDAS',
        description='Oil refinery point locations across India.',
        unit='refineries',
        license='CC0-1.0',
        r2_prefix='infra/vedas-oil-refineries',
        parquet_url=f'{POWER_BASE}/Vedas_Oil_Refineries.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Oil_Refineries.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    Dataset(
        id='vedas_oil_wells',
        name='Oil wells (VEDAS)',
        level='vedas_oil_wells',
        category='infrastructure',
        source='VEDAS',
        description='Oil well point locations across India.',
        unit='oil wells',
        license='CC0-1.0',
        r2_prefix='infra/vedas-oil-wells',
        parquet_url=f'{POWER_BASE}/Vedas_Oil_Wells.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Oil_Wells.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    Dataset(
        id='vedas_wind_farms',
        name='Wind farms (VEDAS)',
        level='vedas_wind_farms',
        category='infrastructure',
        source='VEDAS',
        description='Wind farm point locations across India.',
        unit='wind farms',
        license='CC0-1.0',
        r2_prefix='infra/vedas-wind-farms',
        parquet_url=f'{POWER_BASE}/Vedas_Wind_Farms.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Wind_Farms.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    Dataset(
        id='vedas_ethanol_plants',
        name='Ethanol plants (VEDAS)',
        level='vedas_ethanol_plants',
        category='infrastructure',
        source='VEDAS',
        description='Ethanol production plant locations across India.',
        unit='ethanol plants',
        license='CC0-1.0',
        r2_prefix='infra/vedas-ethanol-plants',
        parquet_url=f'{POWER_BASE}/Vedas_Ethanol_Plants.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Ethanol_Plants.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    Dataset(
        id='vedas_solar_plants',
        name='Solar power plants (VEDAS)',
        level='vedas_solar_plants',
        category='infrastructure',
        source='VEDAS',
        description='Solar power plant point locations across India.',
        unit='solar plants',
        license='CC0-1.0',
        r2_prefix='infra/vedas-solar-plants',
        parquet_url=f'{POWER_BASE}/Vedas_Solar_Power_Plants.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Solar_Power_Plants.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    Dataset(
        id='vedas_solar_panel_areas',
        name='Solar panel areas (VEDAS)',
        level='vedas_solar_panel_areas',
        category='infrastructure',
        source='VEDAS',
        description='Solar panel array polygon boundaries across India.',
        unit='solar panel areas',
        license='CC0-1.0',
        r2_prefix='infra/vedas-solar-panel-areas',
        parquet_url=f'{POWER_BASE}/Vedas_Solar_Panel_Areas.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Solar_Panel_Areas.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap'),
    ),
    # ── Wave 2 — natural disasters (environment category) ──────────────
    Dataset(
        id='ndem_floods_1998_2022',
        name='Flood inundation 1998-2022 (NDEM)',
        level='ndem_floods_1998_2022',
        category='environment',
        source='NDEM',
        description='Pan-India satellite-derived flood inundation polygons from 1998 to 2022, compiled by NDEM (NRSC/ISRO). Complements the older India Flood Inventory v3 event catalogue.',
        unit='flood inundation polygons',
        license='CC0-1.0',
        r2_prefix='environment/ndem-floods-1998-2022',
        parquet_url=f'{ND_FLOODS_BASE}/NDEM_All_India_Flood_Innundation_1998_to_2022.parquet',
        pmtiles_url=f'{ND_FLOODS_BASE}/NDEM_All_India_Flood_Innundation_1998_to_2022.pmtiles',
        source_url='https://ndem.nrsc.gov.in/',
        source_org='NDEM (NRSC / ISRO)',
        notes=RAMSERAPH_NOTE.format(src='NDEM all-India flood inundation 1998-2022'),
    ),
    Dataset(
        id='gsi_landslide_inventory',
        name='Landslide inventory (GSI)',
        level='gsi_landslide_inventory',
        category='environment',
        source='GSI',
        description='Geological Survey of India landslide inventory — pan-India catalogue of historical landslide occurrences with metadata.',
        unit='landslides',
        license='CC0-1.0',
        r2_prefix='environment/gsi-landslide-inventory',
        parquet_url=f'{ND_LANDSLIDES_BASE}/GSI_Landslide_Inventory.parquet',
        pmtiles_url=f'{ND_LANDSLIDES_BASE}/GSI_Landslide_Inventory.pmtiles',
        source_url='https://gsi.gov.in/',
        source_org='Geological Survey of India',
        notes=RAMSERAPH_NOTE.format(src='GSI landslide inventory'),
    ),
    Dataset(
        id='ndem_landslide_hazard',
        name='Landslide hazard zones (NDEM)',
        level='ndem_landslide_hazard',
        category='environment',
        source='NDEM',
        description='Landslide hazard zonation polygons across India from NDEM, classifying terrain by landslide susceptibility.',
        unit='hazard zones',
        license='CC0-1.0',
        r2_prefix='environment/ndem-landslide-hazard',
        parquet_url=f'{ND_LANDSLIDES_BASE}/NDEM_Landslide_Hazard.parquet',
        pmtiles_url=f'{ND_LANDSLIDES_BASE}/NDEM_Landslide_Hazard.pmtiles',
        source_url='https://ndem.nrsc.gov.in/',
        source_org='NDEM (NRSC / ISRO)',
        notes=RAMSERAPH_NOTE.format(src='NDEM landslide hazard zonation'),
    ),
    Dataset(
        id='ngdr_earthquakes',
        name='Earthquake epicentres (NGDR)',
        level='ngdr_earthquakes',
        category='environment',
        source='NGDR',
        description='Historical earthquake epicentre points across India from the National Geoscience Data Repository (GSI Bhukosh). Complements the BIS IS 1893:2016 seismic hazard zones we already host.',
        unit='earthquake events',
        license='CC0-1.0',
        r2_prefix='environment/ngdr-earthquakes',
        parquet_url=f'{ND_EARTHQUAKES_BASE}/NGDR_Earthquakes.parquet',
        pmtiles_url=f'{ND_EARTHQUAKES_BASE}/NGDR_Earthquakes.pmtiles',
        source_url='https://bhukosh.gsi.gov.in/',
        source_org='NGDR / GSI Bhukosh',
        notes=RAMSERAPH_NOTE.format(src='NGDR earthquake epicentres'),
    ),
    # Overture places moved to scripts/bake_overture_places.py (baked straight
    # from Overture's releases; this mirror stopped at the Dec 2023 alpha).

    Dataset(
        id='ndem_cyclone_tracks',
        name='Cyclone tracks (NDEM)',
        level='ndem_cyclone_tracks',
        category='environment',
        source='NDEM',
        description='Historical cyclone track line geometries across the Indian Ocean basins, compiled by NDEM.',
        unit='cyclone tracks',
        license='CC0-1.0',
        r2_prefix='environment/ndem-cyclone-tracks',
        parquet_url=f'{ND_CYCLONES_BASE}/NDEM_Cyclones_ctl.parquet',
        pmtiles_url=f'{ND_CYCLONES_BASE}/NDEM_Cyclones_ctl.pmtiles',
        source_url='https://ndem.nrsc.gov.in/',
        source_org='NDEM (NRSC / ISRO)',
        notes=RAMSERAPH_NOTE.format(src='NDEM cyclone track lines') + ' Line geometry — see ndem_cyclones_ctp for the time-step point positions when needed.',
    ),

    Dataset(
        id='vedas_solar_panels_ai_2023',
        name='Solar panels — AI-detected (VEDAS 2023)',
        level='vedas_solar_panels_ai_2023',
        category='infrastructure',
        source='VEDAS',
        description='AI-derived solar panel footprints across India from VEDAS, 2023 snapshot. Complements the manually curated solar plants layer.',
        unit='solar panels',
        license='CC0-1.0',
        r2_prefix='infra/vedas-solar-panels-ai-2023',
        parquet_url=f'{POWER_BASE}/Vedas_Solar_Panels_AI_2023.parquet',
        pmtiles_url=f'{POWER_BASE}/Vedas_Solar_Panels_AI_2023.pmtiles',
        source_url='https://vedas.sac.gov.in/energymap/',
        source_org='ISRO VEDAS Energymap',
        notes=RAMSERAPH_NOTE.format(src='ISRO VEDAS energymap (AI-derived)'),
    ),
    # ── SBM urban local bodies + wards (Nov 2026) ──────────────────────
    # National coverage (3,300 ULBs, 70k wards). Published as the source has
    # it; city ward layers stay the better answer where bharatlas has them.
    Dataset(
        id='sbm_wards',
        name='Urban wards, all India (SBM)',
        level='sbm_wards',
        category='city-wards',
        source='SBM',
        description=('Ward boundaries for about 3,300 towns and cities from Swachh Bharat Mission (Urban). '
                     'Quality varies by town: some repeat wards or use an older delimitation, so where '
                     'bharatlas has a city ward map, prefer it. No data for West Bengal, Tripura, Mizoram or Manipur.'),
        unit='wards',
        license='CC0-1.0',
        r2_prefix='boundaries/sbm-wards',
        parquet_url=f'{SBM_URBAN_BASE}/SBM_Wards.parquet',
        pmtiles_url=f'{SBM_URBAN_BASE}/SBM_Wards.pmtiles',
        source_url='https://sbmurban.org/',
        source_org='Swachh Bharat Mission (Urban), MoHUA',
        notes=SBM_NOTE,
        bake_all_formats=True,
        kml_name_field='wardname',
    ),
    Dataset(
        id='sbm_ulbs',
        name='Towns and cities, all India (SBM)',
        level='sbm_ulbs',
        category='boundaries',
        source='SBM',
        description=('Boundaries of about 3,370 urban local bodies (municipal corporations, councils and '
                     'nagar panchayats) from Swachh Bharat Mission (Urban). No data for Tripura, Mizoram or Manipur.'),
        unit='towns and cities',
        license='CC0-1.0',
        r2_prefix='boundaries/sbm-ulbs',
        parquet_url=f'{SBM_URBAN_BASE}/SBM_ULBs.parquet',
        pmtiles_url=f'{SBM_URBAN_BASE}/SBM_ULBs.pmtiles',
        source_url='https://sbmurban.org/',
        source_org='Swachh Bharat Mission (Urban), MoHUA',
        notes=SBM_NOTE,
        bake_all_formats=True,
        kml_name_field='ulbnm',
    ),
    # ── Facilities batch (Nov 2026) ────────────────────────────────────
    # Licences traced to the original: hospitals = data.gov.in (GODL);
    # schools = NCOG states no terms, so the compiler's CC0 applies. Held
    # (original requires permission): RBI branches, PostalGIS. IR stations/tracks
    # came in later under policy B (see below).
    Dataset(
        id='nhp_hospitals',
        name='Hospitals directory (NHP 2025)',
        level='nhp_hospitals',
        category='health-edu',
        source='NHP',
        description=location_check.DESCRIPTION,
        unit='hospitals',
        license='GODL-India',
        r2_prefix='healthcare/nhp-hospitals',
        parquet_url=f'{FAC_HEALTH_BASE}/NHP_Hospital_Directory_2025.parquet',
        pmtiles_url=f'{FAC_HEALTH_BASE}/NHP_Hospital_Directory_2025.pmtiles',
        source_url='https://www.data.gov.in/',
        source_org='National Health Portal (MoHFW), via data.gov.in',
        notes=RAMSERAPH_NOTE.format(src='the data.gov.in NHP hospital directory') + ' Licence: GODL-India.',
        bake_all_formats=True,
        kml_name_field='Hospital_Name',
    ),
    Dataset(
        id='nin_health_facilities',
        name='Health facilities (NIN 2025)',
        level='nin_health_facilities',
        category='health-edu',
        source='NHP',
        description=('Public health facilities registered with a National Identification Number (NIN): '
                     'sub-centres, primary and community health centres and hospitals, with address and type. Kerala has only 2 rows in this list.'),
        unit='health facilities',
        license='GODL-India',
        r2_prefix='healthcare/nin-health-facilities',
        parquet_url=f'{FAC_HEALTH_BASE}/Datagov_NIN_Health_Facilties_2025.parquet',
        pmtiles_url=f'{FAC_HEALTH_BASE}/Datagov_NIN_Health_Facilties_2025.pmtiles',
        source_url='https://www.data.gov.in/',
        source_org='National Health Portal (MoHFW), via data.gov.in',
        notes=RAMSERAPH_NOTE.format(src='the data.gov.in NIN health facilities list') + ' Licence: GODL-India.',
        bake_all_formats=True,
        kml_name_field='health_facility_name',
    ),
    Dataset(
        id='udise_schools',
        name='Schools (UDISE)',
        level='udise_schools',
        category='health-edu',
        source='UDISE',
        description=('About 2.9 million schools from UDISE (Ministry of Education) as mapped by NCOG: '
                     'UDISE code, management, category, year established, enrolment, teachers, '
                     'electricity and drinking water, with LGD state and district codes. About 920,000 '
                     'schools have no state or district in the source; the shapefile has one file per state.'),
        unit='schools',
        license='CC0-1.0',
        r2_prefix='education/udise-schools',
        parquet_url=f'{FAC_EDU_BASE}/NCOG_UDISE_Schools.parquet',
        pmtiles_url=f'{FAC_EDU_BASE}/NCOG_UDISE_Schools.pmtiles',
        source_url='https://ncog.gov.in/',
        source_org='UDISE+ (Ministry of Education), mapped by NCOG (BISAG-N)',
        notes=RAMSERAPH_NOTE.format(src='NCOG UDISE schools') + (
            ' Licence: CC0 1.0 from the compiler (the source states no terms);'
            ' credit DataMeet, UDISE+ and NCOG.'),
        bake_all_formats=True,
        kml_name_field='school_nam',
        shp_split_by='state_name',  # one India-wide .dbf is 5.8 GB
    ),
    # ── Significant batch, policy B (Nov 2026) ─────────────────────────
    # Left out: mining leases (lessee names, phones, emails) and Rajasthan
    # police (editor name + mobile on every row): personal data.
    republished('fsi_circles', 'Forest circles (FSI)', 'environment', 'FSI', 'indian_admin_boundaries/forests', 'FSI_Circles', 'Forest administrative circles from the Forest Survey of India, the level above divisions.', 'circle polygons', 'https://fsi.nic.in/', 'Forest Survey of India (MoEFCC)', 'Circle_Nam', 'environment/fsi-circles'),
    republished('fsi_divisions', 'Forest divisions (FSI)', 'environment', 'FSI', 'indian_admin_boundaries/forests', 'FSI_Divisions', 'Forest divisions from the Forest Survey of India, with circle and state.', 'division polygons', 'https://fsi.nic.in/', 'Forest Survey of India (MoEFCC)', 'Division', 'environment/fsi-divisions'),
    republished('fsi_ranges', 'Forest ranges (FSI)', 'environment', 'FSI', 'indian_admin_boundaries/forests', 'FSI_Ranges', 'Forest ranges from the Forest Survey of India, with division, circle, district and LGD codes.', 'range polygons', 'https://fsi.nic.in/', 'Forest Survey of India (MoEFCC)', 'Range', 'environment/fsi-ranges'),
    republished('fsi_beats', 'Forest beats (FSI)', 'environment', 'FSI', 'indian_admin_boundaries/forests', 'FSI_Beats', 'Forest beats, the smallest unit of forest administration, from the Forest Survey of India, with reserved forest, compartment, range, division and LGD codes. Many name fields are blank in the source.', 'beat polygons', 'https://fsi.nic.in/', 'Forest Survey of India (MoEFCC)', 'Beat_Name', 'environment/fsi-beats'),
    republished('wildlife_corridors', 'Wildlife reserves and corridors (PARIVESH)', 'environment', 'Parivesh', 'indian_admin_boundaries/forests', 'Bharatmaps_Parivesh_Wildlife_Reserves_and_Corridors', 'Tiger reserves, wildlife corridors and other reserves from PARIVESH, the environment ministry clearance portal.', 'reserves and corridors', 'https://parivesh.nic.in/', 'PARIVESH (MoEFCC), via Bharatmaps', 'name', 'environment/wildlife-corridors'),
    republished('crz2019_zones', 'Coastal Regulation Zones 2019 (PARIVESH)', 'environment', 'Parivesh', 'indian_admin_boundaries/coastal', 'Bharatmaps_Parivesh_CRZ2019_Regulatory_Zones', 'Coastal Regulation Zone areas (CRZ-I to CRZ-IV) under the CRZ Notification 2019, from approved Coastal Zone Management Plans. For reference; the approved state CZMP maps are the legal record. The source covers Maharashtra, Karnataka and Odisha only.', 'zone polygons', 'https://parivesh.nic.in/', 'PARIVESH (MoEFCC), via Bharatmaps', 'category', 'environment/crz2019-zones'),
    republished('crz2019_lines', 'Coastal regulation lines 2019 (PARIVESH)', 'environment', 'Parivesh', 'indian_admin_boundaries/coastal', 'Bharatmaps_Parivesh_CRZ2019_Regulatory_Lines', 'High tide, low tide, hazard and no-development lines under the CRZ Notification 2019. For reference; the approved state CZMP maps are the legal record. The source covers Maharashtra, Karnataka and Odisha only.', 'lines', 'https://parivesh.nic.in/', 'PARIVESH (MoEFCC), via Bharatmaps', 'category', 'environment/crz2019-lines'),
    republished('gw_quality_premonsoon', 'Groundwater quality, pre-monsoon (Bhuvan)', 'water', 'Bhuvan', 'indian_land_features/groundwater-prospects', 'Bhuvan_Groundwater_Quality_Premonsoon', 'Pre-monsoon groundwater quality samples (pH, TDS, hardness, fluoride, nitrate, iron, arsenic and more, with a potability class) from Bhuvan. Columns vary by state and year in the source.', 'samples', 'https://bhuvan.nrsc.gov.in/', 'Bhuvan (NRSC, ISRO)', 'GWQ', 'water/gw-quality-premonsoon'),
    republished('gw_quality_postmonsoon', 'Groundwater quality, post-monsoon (Bhuvan)', 'water', 'Bhuvan', 'indian_land_features/groundwater-prospects', 'Bhuvan_Groundwater_Quality_Postmonsoon', 'Post-monsoon groundwater quality samples (pH, TDS, hardness, fluoride, nitrate, iron, arsenic and more, with a potability class) from Bhuvan. Columns vary by state and year in the source.', 'samples', 'https://bhuvan.nrsc.gov.in/', 'Bhuvan (NRSC, ISRO)', 'GWQ', 'water/gw-quality-postmonsoon'),
    republished('gsi_geology_2m', 'Geology 1:2M (GSI)', 'environment', 'NGDR', 'indian_land_features/geology', 'NGDR_Geology_2M', 'Geological map of India at 1:2 million: rock units with age, supergroup, group and stratigraphy, from the Geological Survey of India.', 'rock units', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'index_', 'environment/gsi-geology-2m'),
    republished('gsi_coal_blocks', 'Coal blocks (GSI)', 'environment', 'NGDR', 'indian_land_features/mining', 'NGDR_Coal_Blocks', 'Coal blocks with coalfield, exploration status, resources and allotted company, from the Geological Survey of India.', 'coal blocks', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'block_name', 'environment/gsi-coal-blocks'),
    republished('gsi_critical_minerals', 'Critical mineral occurrences (GSI)', 'environment', 'NGDR', 'indian_land_features/mining', 'NGDR_Critical_Minerals', 'Critical mineral localities (copper, rare earths, lithium and others) with commodity, resource, grade, host rock and age, from the Geological Survey of India.', 'localities', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'locality', 'environment/gsi-critical-minerals'),
    republished('gsi_lineaments_250k', 'Lineaments 1:250k (GSI)', 'environment', 'NGDR', 'indian_land_features/geomorphology', 'NGDR_Lineament_250k', 'Structural and geomorphic lineaments (faults, fractures, joints) mapped at 1:250,000 by the Geological Survey of India.', 'lineaments', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'l2descript', 'environment/gsi-lineaments-250k'),
    republished('police_stations_ap', 'Police station areas, Andhra Pradesh (APSAC)', 'people', 'APSAC', 'indian_admin_boundaries/police', 'APSAC_Police_station_boundaries', 'Police station jurisdictions in Andhra Pradesh with circle, sub-division, division, district and station phone number.', 'police stations', 'https://apsac.ap.gov.in/', 'Andhra Pradesh Space Applications Centre (APSAC)', 'police_station_name', 'people/police-stations-ap'),
    republished('police_stations_bihar', 'Police station areas, Bihar (i-Bhugoal)', 'people', 'Bhugoal', 'indian_admin_boundaries/police', 'Bhugoal_BH_Police_Thana_Boundaries', 'Police thana jurisdictions in Bihar with district and thana code.', 'thanas', 'https://gis.bih.nic.in/', 'i-Bhugoal (Government of Bihar)', 'PS_NAME', 'people/police-stations-bihar'),
    republished('police_stations_delhi', 'Police station areas, Delhi (GSDL)', 'people', 'GSDL', 'indian_admin_boundaries/police', 'GSDL_DL_Police_Station_Boundaries', 'Police station jurisdictions in Delhi with district, sub-division and range.', 'police stations', 'https://gsdl.org.in/', 'Geospatial Delhi Limited (GSDL)', 'POL_STN_NM', 'people/police-stations-delhi'),
    republished('police_stations_tn', 'Police station areas, Tamil Nadu (TNGIS)', 'people', 'TNGIS', 'indian_admin_boundaries/police', 'TNGIS_TN_Police_Station_Boundaries', 'Law-and-order police station jurisdictions in Tamil Nadu with district and taluk.', 'police stations', 'https://tngis.tn.gov.in/', 'TNGIS (Government of Tamil Nadu)', 'police_station_name', 'people/police-stations-tn'),
    republished('traffic_police_stations_tn', 'Traffic police station areas, Tamil Nadu (TNGIS)', 'people', 'TNGIS', 'indian_admin_boundaries/police', 'TNGIS_TN_Traffic_Police_Station_Boundaries', 'Traffic police station jurisdictions in Tamil Nadu with district and taluk.', 'police stations', 'https://tngis.tn.gov.in/', 'TNGIS (Government of Tamil Nadu)', 'police_station', 'people/traffic-police-stations-tn'),
    republished('police_stations_telangana', 'Police station areas, Telangana (TGRAC)', 'people', 'TGRAC', 'indian_admin_boundaries/police', 'TRACGIS_TG_Police_Station_Boundaries', 'Police station jurisdictions in Telangana with mandal, district, circle and sub-division.', 'police stations', 'https://tgrac.telangana.gov.in/', 'Telangana Remote Sensing Applications Centre (TGRAC)', 'PS_Name', 'people/police-stations-telangana'),
    republished('marine_police_stations', 'Marine police station areas (NCOG)', 'people', 'NCOG', 'indian_admin_boundaries/police', 'NCOG_Marine_Police_Boundaries', 'Coastal villages grouped by marine police station, with LGD state, district and sub-district codes.', 'areas', 'https://ncog.gov.in/', 'National Centre of Geo-informatics (BISAG-N)', 'vname', 'people/marine-police-stations'),
    republished('amrit_sarovar_ponds', 'Amrit Sarovar ponds', 'water', 'AmritSarovar', 'indian_water_features/waterbodies', 'Amrit_Sarovar_Water_Observatory_Ponds', 'Ponds built or rejuvenated under Mission Amrit Sarovar (mostly via MGNREGA), with status, scheme, village, block and district.', 'ponds', 'https://amritsarovar.gov.in/', 'Mission Amrit Sarovar (Ministry of Rural Development), via the Water Observatory', 'Name_of_Sarovar', 'water/amrit-sarovar-ponds'),
    republished('jjm_facilities', 'Jal Jeevan Mission facilities', 'infrastructure', 'JJM', 'indian_facilities/jjm-facilities', 'JJM_facilities', 'Schools, anganwadis and other public institutions in rural habitations recorded by the Jal Jeevan Mission, plus about 6 lakh drinking-water sources (category water_source), with category, class and LGD village code.', 'facilities', 'https://jaljeevanmission.gov.in/', 'Jal Jeevan Mission (Ministry of Jal Shakti)', 'fac_name', 'infrastructure/jjm-facilities'),
    # ── NGDR underground (Nov 2026, policy B) ───────────────────────────
    # Still held: every mining lease file (major, minor and other; NGDR and
    # NCOG) names private lessees, many with phones and emails.
    republished('gsi_drilling_boreholes', 'Mineral exploration boreholes (GSI)', 'environment', 'NGDR', 'indian_land_features/mining', 'NGDR_Mining_Exploration_Drilling_Boreholes', 'Boreholes drilled in mineral exploration, with commodity, stage of investigation, depth, inclination, collar level, prospect, block and dates, from the Geological Survey of India.', 'boreholes', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'borehole_name', 'environment/gsi-drilling-boreholes'),
    republished('gsi_hydrocarbon_blocks', 'Oil and gas blocks (NGDR)', 'environment', 'NGDR', 'indian_land_features/mining', 'NGDR_Hydrocarbon_Blocks', 'Oil and gas blocks and fields, onland and offshore: nomination, PSC, HELP and OALP, discovered small field and coal bed methane blocks and producing fields, with basin, operator and status, from Directorate General of Hydrocarbons data in the National Geoscience Data Repository. Name columns differ by block type.', 'blocks and fields', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'blk_name', 'environment/gsi-hydrocarbon-blocks'),
    republished('gsi_mineral_deposits', 'Mineral deposits (GSI)', 'environment', 'NGDR', 'indian_land_features/mining', 'NGDR_Mineral_Deposits', 'Mineral deposits of every commodity (copper, iron, bauxite, gold, lead-zinc, manganese, chromite, diamond and more) with metallogenic belt, reserve, grade, host rock and formation, from the Geological Survey of India.', 'deposits', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'locality', 'environment/gsi-mineral-deposits'),
    republished('gsi_geothermal_springs', 'Geothermal springs (GSI)', 'environment', 'NGDR', 'indian_water_features/natural', 'NGDR_Geothermal_Springs', 'Hot and thermal springs with temperature, pH, dissolved salts, mass flow and spring type, from the Geological Survey of India.', 'springs', 'https://bhukosh.gsi.gov.in/', 'Geological Survey of India (NGDR / Bhukosh)', 'location', 'environment/gsi-geothermal-springs'),
    # ── West Bengal wards + Indian Railways (Nov 2026, policy B) ────────
    # SBM wards have no West Bengal; WB AMRUT covers 52 towns (not Kolkata,
    # which has wards_kolkata). Railways were held until policy B.
    republished('wb_amrut_wards', 'Urban wards, West Bengal (AMRUT)', 'city-wards', 'WBAMRUT', 'indian_admin_boundaries/urban', 'WB_AMRUT_Wards', 'Ward boundaries for 52 West Bengal towns and cities from the state AMRUT GIS, with ward number, town and district codes. Fills the West Bengal gap in the national SBM wards; Kolkata has its own ward map.', 'wards', 'https://nagargispariseva.wb.gov.in/', 'West Bengal AMRUT (Nagar GIS Pariseva)', 'Ward_No', 'boundaries/wb-amrut-wards'),
    republished('wb_amrut_ulbs', 'Towns and cities, West Bengal (AMRUT)', 'boundaries', 'WBAMRUT', 'indian_admin_boundaries/urban', 'WB_AMRUT_ULBs', 'Boundaries of 57 West Bengal urban local bodies (municipal corporations, municipalities and development authorities) from the state AMRUT GIS. Kolkata is not included.', 'towns and cities', 'https://nagargispariseva.wb.gov.in/', 'West Bengal AMRUT (Nagar GIS Pariseva)', 'Name', 'boundaries/wb-amrut-ulbs'),
    # ir_stations is owned by bake_ir_stations_merged.py since 2026-11-18 (the merged
    # CRIS + GatiShakti + Wikidata set replaced this IRGIS-only republish).
    republished('ir_tracks', 'Railway tracks (Indian Railways GIS)', 'transport', 'IRGIS', 'indian_transport/railways', 'IR_Tracks', 'Railway track segments from the Indian Railways GIS portal, with section, zone, division, chainage and state.', 'track segments', 'https://irgeoportal.gov.in/', 'Indian Railways GIS portal (CRIS)', 'tmssection', 'transport/ir-tracks'),
]


http_download = pipeline.download  # old name, kept for callers and tests


def bake_whole_layer(d: Dataset, src_parquet: Path, bake_dir: Path | None = None,
                     basename: str | None = None) -> dict[str, Path]:
    """pipeline.bake_whole_layer, baking under WORK/bake_<id> by default."""
    return pipeline.bake_whole_layer(d, src_parquet, bake_dir or WORK / f'bake_{d.id}', basename)


def merge_layer_into_catalog(
    catalog: dict,
    d: Dataset,
    parquet_bytes: int,
    pmtiles_bytes: int | None,
    features: int,
    bakes_info: dict[str, dict] | None = None,
    names: dict[str, str] | None = None,
) -> dict:
    """Merge a Dataset ingest result into a catalog dict in place. Returns
    the same dict (mutated) so callers can chain or test.

    Pure function — no file I/O, no Path stat calls. patch_catalog() wraps
    this with the read-modify-write loop across the three on-disk catalogs.
    The pure split exists so the round-trip stability of the merge can be
    asserted in test_catalog_idempotent.py.

    `bakes_info` shape: {fmt: {'name': str, 'bytes': int}} for any
    whole-layer formats (geojson/kml/shapefile) freshly baked in this run.
    When absent, prev catalog's bake blocks are carried over.

    `names`: {fmt: the content-versioned file name the parquet and pmtiles were
    published under}; without one the upstream file name (older entries). Tiles
    this run did not publish (pmtiles_bytes None) keep the previous block.
    """
    names = names or {}
    parquet_block: dict = {
        'url': f'{R2_PUBLIC}/{d.r2_prefix}/{names.get("parquet", Path(d.parquet_url).name)}',
        'upstream_url': d.parquet_url,
        'bytes': parquet_bytes,
    }
    pmtiles_block: dict | None = (
        {
            'url': f'{R2_PUBLIC}/{d.r2_prefix}/{names.get("pmtiles", Path(d.pmtiles_url).name)}',
            'upstream_url': d.pmtiles_url,
            'bytes': pmtiles_bytes,
        }
        if d.pmtiles_url
        else None
    )
    # Fields owned by THIS ingest (will overwrite existing values).
    ingest_owned = {
        'id': d.id,
        'level': d.level,
        'source': d.source,
        'rows': features,
        'parquet': parquet_block,
        'pmtiles': pmtiles_block,
        'licence': d.license,
        'attribution': {
            'primary': {'name': d.source_org, 'url': d.source_url},
            'publisher': None,
        },
        'category': d.category,
        'provenance': 'curated',
        'notes': d.notes,
    }
    level_meta = {
        'label': d.name,
        'unit': d.unit,
        'description': d.description,
    }

    catalog.setdefault('layers', [])
    catalog.setdefault('level_meta', {})

    # Find existing entry (if any) so we can preserve whole-layer bakes
    # + any other field we're not authoritative over.
    prev = next((l for l in catalog['layers'] if l.get('id') == d.id), None)
    merged: dict = dict(prev) if prev else {}
    merged.update(ingest_owned)
    # Rebaked tiles and parquet (versioned keys) stay; see wants_upstream_pmtiles().
    keep_all_rebaked(merged, prev)
    if pmtiles_block and pmtiles_bytes is None and (prev or {}).get('pmtiles'):
        merged['pmtiles'] = prev['pmtiles']  # not published this run: never name a key it did not upload
    # Whole-layer bakes: prefer fresh bakes from this run; otherwise
    # carry forward whatever previous run (or bake_whole_layer.py) wrote.
    bakes_local = bakes_info or {}
    for fmt in ('geojson', 'kml', 'shapefile'):
        if fmt in bakes_local:
            merged[fmt] = {
                'url': f'{R2_PUBLIC}/{d.r2_prefix}/{bakes_local[fmt]["name"]}',
                'bytes': bakes_local[fmt]['bytes'],
            }
        elif prev and prev.get(fmt) is not None:
            merged[fmt] = prev[fmt]
        else:
            merged.setdefault(fmt, None)
    # fetched_at drives the card's "Updated" line: set it on first ingest,
    # keep it on re-runs (the merge must stay a no-op the second time).
    if not merged.get('fetched_at'):
        merged['fetched_at'] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    merged = pipeline.licence_labelled(merged)   # the publisher's reviewed licence and credit, not the compiler's
    catalog['layers'] = pipeline.upsert_by_id(catalog['layers'], merged)
    catalog['level_meta'][d.level] = level_meta
    # The home prerender (web/scripts/prerender.mjs:311) iterates
    # catalog.level_order to render external level rows; a missing entry
    # silently hides the layer from the home grid even though catalog.json
    # has the layer + level_meta. Keep this list in sync on every patch.
    order = catalog.setdefault('level_order', [])
    if d.level not in order:
        order.append(d.level)
    return catalog


def patch_catalog(d: Dataset, parquet_bytes: int, pmtiles_bytes: int | None, features: int,
                  bakes: dict[str, Path] | None = None, names: dict[str, str] | None = None) -> None:
    """Patch the git-tracked root catalog.json with the new layer (never
    rebuild it). web/public/catalog.json is a gitignored copy the web build
    overwrites, so it is not touched here.

    Idempotent on re-ingest: preserves any existing layer fields we don't
    explicitly set here (whole-layer bakes geojson/kml/shapefile from
    bake_whole_layer.py, prior fetched_at, etc.). Only fields directly
    derivable from this ingest get overwritten. `names`: {fmt: published
    (content-versioned) file name}.
    """
    names = names or {}
    # Resolve Path → {name, bytes} so the merge can stay pure / testable.
    bakes_info: dict[str, dict] = {
        fmt: {'name': names.get(fmt, p.name), 'bytes': p.stat().st_size}
        for fmt, p in (bakes or {}).items()
    }
    f = ROOT / 'catalog.json'
    c = json.loads(f.read_text())
    pipeline.write_json(f, merge_layer_into_catalog(c, d, parquet_bytes, pmtiles_bytes, features, bakes_info, names))


def append_manifest(d: Dataset, parquet_bytes: int, pmtiles_bytes: int | None, features: int,
                    pmtiles_file: str | None = None, parquet_file: str | None = None) -> None:
    """Append (or replace) an entry in scripts/external-ingested.json, the
    ingest manifest (build_catalog's LAYERS and populate_source_check read it).
    `pmtiles_file` / `parquet_file`: the R2 name when it is not the upstream
    one (a versioned key)."""
    f = ROOT / 'scripts' / 'external-ingested.json'
    items = pipeline.upsert_by_id(json.loads(f.read_text()), {
        'id': d.id,
        'name': d.name,
        'level': d.level,
        'category': d.category,
        'source': d.source,
        'description': d.description,
        'unit': d.unit,
        'features': features,
        'license': d.license,
        'r2_prefix': d.r2_prefix,
        'parquet_file': parquet_file or Path(d.parquet_url).name,
        'parquet_bytes': parquet_bytes,
        'pmtiles_file': pmtiles_file or (Path(d.pmtiles_url).name if d.pmtiles_url else None),
        'pmtiles_bytes': pmtiles_bytes,
        'source_url': d.source_url,
        'source_org': d.source_org,
        'notes': d.notes,
    })
    pipeline.write_json(f, items)


def current_catalog_layer(layer_id: str) -> dict | None:
    """The layer's entry in the repo-root catalog.json, or None."""
    f = ROOT / 'catalog.json'
    if not f.exists():
        return None
    return next((l for l in json.loads(f.read_text()).get('layers', []) if l.get('id') == layer_id), None)


def wants_upstream_pmtiles(d: Dataset) -> bool:
    """Download and upload ramSeraph's tiles, unless the layer opted out or
    the catalog already serves tiles bharatlas rebaked (re-uploading the
    upstream tiles would only bring back the heavy low-zoom tiles the rebake
    replaced; the old key stays on R2 until r2_prune.py prunes it)."""
    if not d.pmtiles_url:
        return False
    return not is_rebaked((current_catalog_layer(d.id) or {}).get('pmtiles'))


def ingest(d: Dataset, upload: bool = True) -> None:
    """Download, flatten, bake every format, then (upload=True) put the files
    on R2 and record the layer in the manifest + catalog. upload=False builds
    the same local files under WORK for checking, and records nothing: the
    catalog must never point at files that are not on R2."""
    print(f'\n→ {d.id}' + ('' if upload else '  (no upload: local build only)'))

    WORK.mkdir(parents=True, exist_ok=True)
    raw_parquet = WORK / f'_raw_{d.id}.parquet'
    flat_parquet = WORK / f'{d.id}.parquet'

    http_download(d.parquet_url, raw_parquet)

    if pipeline.is_fresh(flat_parquet, raw_parquet):
        features = pipeline.parquet_rows(flat_parquet)
        print(f'  flat parquet up to date; features: {features:,}')
    else:
        with pipeline.atomic_output(flat_parquet) as part:
            features, cols = rebake_flatten_bbox(raw_parquet, part)
        print(f'  features: {features:,}; columns post-flatten: {cols}')

    parquet = laid_out(d.id, flat_parquet)  # a layer /nearby or /ground reads by point keeps its layout
    pq_bytes = parquet.stat().st_size
    # {format: (local file, the name it is published under before versioning)}
    files = {'parquet': (parquet, Path(d.parquet_url).name)}

    pm_bytes: int | None = None
    if wants_upstream_pmtiles(d):
        raw_pmtiles = WORK / f'{d.id}.pmtiles'
        http_download(d.pmtiles_url, raw_pmtiles)
        pm_bytes = raw_pmtiles.stat().st_size
        files['pmtiles'] = (raw_pmtiles, Path(d.pmtiles_url).name)
    elif d.pmtiles_url:
        print('  pmtiles kept: the catalog already has tiles bharatlas rebaked (scripts/rebake_tiles.py)')
    else:
        print('  pmtiles skipped (opted out for this layer)')

    # Whole-layer geojson/kml/shapefile bakes (≤ WHOLE_LAYER_MAX_MB unless the
    # layer sets bake_all_formats), from the flat parquet.
    bakes = bake_whole_layer(d, flat_parquet)
    files.update({fmt: (path, path.name) for fmt, path in bakes.items()})

    if not upload:
        for local, _ in files.values():
            print(f'  built {local}  ({local.stat().st_size:,} bytes)')
        print(f'  ✓ {d.id}: {len(files)} files built locally; R2, manifest and catalog untouched')
        return

    pipeline.LICENCE_GATE(d.id)   # before anything goes live: the licence must read as reviewed
    s3 = r2_client()
    # R2 serves every object immutable: new bytes get a new key, an unchanged file keeps its key.
    names = {fmt: versioned_key(name, file_md5(local)) for fmt, (local, name) in files.items()}
    for fmt, (local, _) in files.items():
        r2_upload(s3, local, f'{d.r2_prefix}/{names[fmt]}', new_only=True)

    append_manifest(d, pq_bytes, pm_bytes, features, pmtiles_file=names.get('pmtiles'), parquet_file=names['parquet'])
    patch_catalog(d, pq_bytes, pm_bytes, features, bakes, names)
    print(f'  ✓ {d.id}: catalog + manifest patched ({len(bakes)} extra bakes)')
    if d.id in location_check.LAYERS:   # the published layer carries location_check: bake it again
        print(f'  next: python3 -u scripts/bake_location_check.py {d.id} fetch|bake|upload|register')


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(line_buffering=True)  # progress lines show as they happen
    upload = '--no-upload' not in argv
    argv, minutes = pipeline.take_max_minutes([a for a in argv if a != '--no-upload'], 300)
    deadline = pipeline.Deadline(minutes)
    for key in ('CLOUDFLARE_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY'):
        if upload and key not in os.environ:
            print(f'ERROR: {key} not set in env')
            return 2

    targets = DATASETS
    if len(argv) > 1:
        needle = argv[1]
        targets = [d for d in DATASETS if needle in d.id]
        if not targets:
            print(f'No dataset matched "{needle}". Available: {[d.id for d in DATASETS]}')
            return 2

    failed = []
    for d in targets:
        try:
            deadline.check(d.id)
        except pipeline.OutOfTime as e:
            print(f'STOPPED: {e} (--max-minutes {minutes:g}); finished layers are done, re-run to continue')
            return 3
        try:
            ingest(d, upload=upload)
        except Exception as e:  # noqa: BLE001  (one bad source must not stop the rest)
            failed.append(d.id)
            print(f'  FAIL {d.id}: {type(e).__name__}: {e}')
    if failed:
        print(f'\n{len(failed)} of {len(targets)} layer(s) failed: {", ".join(failed)}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
