"""Export validated analysis datasets for the Tableau dashboard."""
import csv
import hashlib
import json

import numpy as np
from shapely import points
from shapely.geometry import MultiPolygon, mapping, shape
from shapely.strtree import STRtree

from locker_location.config import ROOT
from locker_location.pipeline import bundle

RESULTS = ROOT / 'data/processed/analysis'
OUT = ROOT / 'reports/tableau'
FIELDS = ['View', 'Metric', 'Metric display', 'Metric value', 'Order', 'Site',
          'Extra households', 'Selection method', 'Walking speed (m/min)',
          'Latitude', 'Longitude', 'Map type', 'Address', 'Area ID', 'Site label']


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    source = bundle()
    publication = read(RESULTS / 'publication.json')
    if publication['inputs'] != read(source / 'export_manifest.json')['inputs']:
        raise ValueError('Published results and export use different inputs')
    baseline = read(RESULTS / 'baseline/baseline.json')
    shortlist = read(RESULTS / 'candidates/shortlist.json')
    blocks = read(RESULTS / 'baseline/block_coverage.json')
    sites = shortlist['shortlist']
    if not np.isclose(shortlist['primary']['incremental_households'], publication['additional_households'], atol=1e-7, rtol=0):
        raise ValueError('Shortlist does not match publication')
    features = read(source / 'detroit_blockgroups.geojson')['features']
    polygons = [shape(feature['geometry']) for feature in features]
    group_ids = [feature['properties']['GEOID'] for feature in features]
    group_rows = {row['geoid']: row for row in read(RESULTS / 'baseline/neighborhood_coverage.json')}
    tree = STRtree(polygons)
    block_indices, group_indices = tree.query(points([[b['longitude'], b['latitude']] for b in blocks]), predicate='within')
    if len(block_indices) != len(blocks) or len(set(block_indices)) != len(blocks):
        raise ValueError('Block-to-area membership is incomplete or ambiguous')
    new_mask = np.zeros(len(blocks), dtype=bool)
    with np.load(RESULTS / 'candidates/primary_portfolio_coverage.npz') as cache:
        indices = cache['block_indices']
        np.testing.assert_allclose(cache['household_weights'], [blocks[i]['allocated_households'] for i in indices], atol=1e-7, rtol=0)
        new_mask[indices[cache['additionally_reached']]] = True
    area_gains = dict.fromkeys(group_ids, 0.)
    for block_index, group_index in zip(block_indices, group_indices):
        if new_mask[block_index]:
            area_gains[group_ids[group_index]] += blocks[block_index]['allocated_households']
    np.testing.assert_allclose(sum(area_gains.values()), publication['additional_households'], atol=1e-7, rtol=0)

    def containing_area(longitude, latitude):
        matches = tree.query(points([[longitude, latitude]]), predicate='within')[1]
        if len(matches) != 1:
            raise ValueError('Expected exactly one Census area for a city location')
        return group_ids[matches[0]]

    rows = []
    primary = shortlist['primary']
    total = baseline['primary']['modeled_households']
    improvement = primary['incremental_households'] / primary['naive_top_five_unique_households'] - 1
    headline = [
        ('Extra households reached', publication['additional_households'], f"{publication['additional_households']:,.0f}"),
        ('Coverage now', publication['baseline_covered_households'] / total, f"{100 * publication['baseline_covered_households'] / total:.2f}%"),
        ('Coverage with five sites', publication['combined_coverage_pct'] / 100, f"{publication['combined_coverage_pct']:.2f}%"),
        ('More reach by avoiding overlap', improvement, f"{100 * improvement:.1f}%"),
    ]
    for order, (metric, value, text) in enumerate(headline, 1):
        rows.append({'View': 'Headlines', 'Metric': metric, 'Metric value': value, 'Metric display': text, 'Order': order})
    area_sites = {group_id: [] for group_id in group_ids}
    short_names = {'La Mexicana Supermercado': 'La Mexicana', 'Trumbull & Selden Market': 'Trumbull & Selden'}
    for site in sites:
        group_id = containing_area(site['longitude'], site['latitude'])
        area_sites[group_id].append(site)
        rows.append({'View': 'Sites', 'Site': site['name'], 'Order': site['order'],
                     'Extra households': site['marginal_incremental_households'],
                     'Site label': f"{site['order']}  {short_names.get(site['name'], site['name'])}",
                     'Latitude': site['latitude'], 'Longitude': site['longitude'],
                     'Map type': 'Proposed location', 'Area ID': group_id,
                     'Address': (site.get('listing_review') or {}).get('address_for_review') or site['address']})
    for locker in read(source / 'lockers.json'):
        if locker['within_detroit_city']:
            rows.append({'View': 'Existing lockers', 'Site': locker['name'], 'Latitude': locker['latitude'],
                         'Longitude': locker['longitude'], 'Map type': 'Existing city locker',
                         'Area ID': containing_area(locker['longitude'], locker['latitude']),
                         'Address': ', '.join(part.strip() for part in locker['address'] if part.strip())})
    for order, (method, gain) in enumerate([
        ('Five highest individual scores', primary['naive_top_five_unique_households']),
        ('Choose sites together', primary['incremental_households']),
    ], 1):
        rows.append({'View': 'Comparison', 'Selection method': method, 'Extra households': gain, 'Order': order})
    for scenario in shortlist['fixed_portfolio_sensitivity']:
        if scenario['access'] != 'all_collected':
            continue
        for method, field in [('Keep the proposed five', 'fixed_primary_five_gain_households'),
                              ('Choose five again', 'reselected_gain_households')]:
            rows.append({'View': 'Walking speed', 'Walking speed (m/min)': scenario['speed_m_min'],
                         'Selection method': method, 'Extra households': scenario[field]})
    np.testing.assert_allclose(sum(row['Extra households'] for row in rows if row['View'] == 'Sites'), publication['additional_households'], atol=1e-7, rtol=0)

    city = shape(read(source / 'detroit_boundary.geojson')['features'][0]['geometry'])
    map_features = []
    for group_id, geometry in zip(group_ids, polygons):
        row = group_rows.get(group_id, {})
        households = row.get('allocated_households', 0.)
        before = row.get('covered_households_estimate', 0.)
        extra = area_gains[group_id]
        clipped = geometry.intersection(city)
        if clipped.geom_type == 'GeometryCollection':
            polygon_parts = []
            for part in clipped.geoms:
                if part.geom_type == 'Polygon': polygon_parts.append(part)
                elif part.geom_type == 'MultiPolygon': polygon_parts.extend(part.geoms)
            clipped = MultiPolygon(polygon_parts)
        if clipped.is_empty or clipped.geom_type not in ('Polygon', 'MultiPolygon'):
            raise ValueError('Invalid clipped Census area: ' + group_id)
        hosts = area_sites[group_id]
        properties = {'Area ID': group_id, 'Included in study': group_id in group_rows,
                      'Estimated households': households, 'Households covered now': before,
                      'Extra households': extra, 'Households covered with five sites': before + extra,
                      'Coverage now': before / households if households > 0 else None,
                      'Coverage with five sites': (before + extra) / households if households > 0 else None,
                      'Households not assessed': row.get('unresolved_households', 0.),
                      'Unassessed share': row.get('unresolved_households', 0.) / households if households > 0 else None,
                      'Site numbers': ', '.join(str(site['order']) for site in hosts),
                      'Proposed locations': '; '.join(site['name'] for site in hosts)}
        map_features.append({'type': 'Feature', 'geometry': mapping(clipped), 'properties': properties})
    np.testing.assert_allclose(sum(f['properties']['Estimated households'] for f in map_features), total, atol=1e-7, rtol=0)
    np.testing.assert_allclose(sum(f['properties']['Households covered with five sites'] for f in map_features),
                               publication['baseline_covered_households'] + publication['additional_households'], atol=1e-7, rtol=0)
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / 'dashboard_data.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    (OUT / 'coverage_areas.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': map_features}, separators=(',', ':'), allow_nan=False) + '\n')
    receipt = {'status': 'validated data export',
               'analysis_run_id': publication['analysis_run_id'], 'inputs': publication['inputs'],
               'data_rows': len(rows), 'map_areas': len(map_features), 'selected_sites': len(sites),
               'csv_views': {view: sum(row['View'] == view for row in rows) for view in sorted({row['View'] for row in rows})},
               'extra_households': publication['additional_households'], 'combined_coverage_pct': publication['combined_coverage_pct'],
               'source_sha256': {str(path.relative_to(ROOT)): digest(path) for path in [RESULTS / 'publication.json', RESULTS / 'baseline/block_coverage.json', RESULTS / 'baseline/neighborhood_coverage.json', RESULTS / 'candidates/shortlist.json', RESULTS / 'candidates/primary_portfolio_coverage.npz']},
               'output_sha256': {name: digest(OUT / name) for name in ['dashboard_data.csv', 'coverage_areas.geojson']}}
    (OUT / 'manifest.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt



def main():
    print(json.dumps(build(), indent=2))


if __name__ == '__main__':
    main()
