"""Check citywide block sizes and origin-location sensitivity of locker access.

Alternative points are geometric stress tests, not observed homes. Household
weights, source lockers, network, speed, and connector policy remain fixed.
"""

import hashlib
import html
import json
import math
import os
from pathlib import Path
import sys

import numpy as np
import shapely
from shapely.geometry import shape, Point, LineString

from locker_location.config import ROOT
from locker_location.analysis.baseline import (
    DATA, project, build_network, allocate_households, snap, routed_distances)

OUT=ROOT/'reports/origin_sensitivity'
SEED=20261206
REPLICATES=20


def percentiles(values):
    values=np.asarray(values,dtype=float)
    return {name:float(np.percentile(values,q)) for name,q in
            [('p10',10),('p25',25),('median',50),('p75',75),('p90',90),('p95',95),('p99',99),('max',100)]}


def dimensions(poly):
    rectangle=poly.minimum_rotated_rectangle
    coords=np.asarray(rectangle.exterior.coords)
    lengths=np.linalg.norm(np.diff(coords,axis=0),axis=1)
    return float(lengths.min()),float(lengths.max())


def shift_inside(poly,origin,direction,fraction=.8):
    """Move toward the first boundary along a ray, never across a polygon gap."""
    direction=np.asarray(direction,dtype=float)
    extent=2*math.hypot(poly.bounds[2]-poly.bounds[0],poly.bounds[3]-poly.bounds[1])+1
    ray=LineString([origin,origin+direction*extent])
    intersection=ray.intersection(poly)
    parts=[intersection] if intersection.geom_type=='LineString' else list(getattr(intersection,'geoms',[]))
    for part in parts:
        if part.geom_type=='LineString' and part.distance(Point(origin))<1e-6:
            offsets=(np.asarray(part.coords)-origin)@direction
            point=origin+direction*max(0,float(offsets.max()))*fraction
            if not poly.covers(Point(point)):raise ValueError('Shift outside polygon')
            return point
    return origin.copy()


def random_inside(poly,count,rng):
    west,south,east,north=poly.bounds
    accepted=[];attempts=0
    while len(accepted)<count and attempts<20000:
        points=rng.uniform([west,south],[east,north],size=(128,2))
        inside=shapely.contains_xy(poly,points[:,0],points[:,1])
        accepted.extend(points[inside].tolist());attempts+=len(points)
    if len(accepted)<count:raise ValueError('Unable to sample polygon interior')
    return np.asarray(accepted[:count])


def main():
    OUT.mkdir(exist_ok=True)
    baseline=json.loads((ROOT/'data/processed/analysis/baseline/baseline.json').read_text())
    for name,checksum in baseline['inputs_sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=checksum:
            raise ValueError('Baseline input changed: '+name)
    blocks=json.loads((DATA/'detroit_blocks2020.json').read_text())
    neighborhoods=json.loads((DATA/'neighborhoods.json').read_text())
    features=json.loads((DATA/'detroit_blockgroups.geojson').read_text())['features']
    geo_path=ROOT/'data/raw/census/wayne_blocks_geometry.geojson'
    raw=json.loads(geo_path.read_text())
    if raw.get('exceededTransferLimit') or raw.get('error'):raise ValueError('Bad geometry response')
    wanted={b['geoid'] for b in blocks}
    shapes={f['properties']['GEOID']:shape(f['geometry']) for f in raw['features'] if f['properties']['GEOID'] in wanted}
    if set(shapes)!=wanted:raise ValueError('Missing or unmatched city block geometry')
    polygons=shapely.transform(np.array([shapes[b['geoid']] for b in blocks],dtype=object),project)
    if not np.all(shapely.is_valid(polygons)):raise ValueError('Invalid Census geometry')
    block_xy=project([[b['longitude'],b['latitude']] for b in blocks])
    if not np.all(shapely.covers(polygons,shapely.points(block_xy))):
        raise ValueError('Census point outside its block')
    weights,membership,groups,bg_polys,allocation=allocate_households(blocks,neighborhoods,features)
    housing=np.array([b['housing_units_2020'] for b in blocks],dtype=float)
    residential=housing>0
    sides=np.array([dimensions(p) for p in polygons])
    areas=shapely.area(polygons)
    sizes={'city_blocks':len(blocks),'blocks_containing_2020_housing_units':int(residential.sum()),
           'short_dimension_m_housing_blocks':percentiles(sides[residential,0]),
           'long_dimension_m_housing_blocks':percentiles(sides[residential,1]),
           'polygon_area_m2_housing_blocks':percentiles(areas[residential]),
           'housing_units_per_housing_block':percentiles(housing[residential]),
           'housing_blocks_longer_than_400m_pct':float(100*np.mean(sides[residential,1]>400)),
           'housing_blocks_longer_than_1000m_pct':float(100*np.mean(sides[residential,1]>1000)),
           'modeled_households_in_blocks_longer_than_400m_pct':float(100*weights[sides[:,1]>400].sum()/weights.sum()),
           'dimension_method':'Minimum rotated bounding rectangle; area is full polygon, including any water; local planar meters'}
    print('Block sizes:',json.dumps(sizes),flush=True)
    active=np.flatnonzero(weights>0)
    bg_projected=shapely.transform(bg_polys,project)
    # Keep all alternative points inside the same 2020 block AND assigned 2024 group.
    domains=shapely.intersection(polygons[active],bg_projected[membership[active]])
    rng=np.random.default_rng(SEED)
    names=['census_interior','geometric_centroid','north_80pct','east_80pct','south_80pct','west_80pct']
    names += [f'random_{i+1:02d}' for i in range(REPLICATES)]
    origins=np.zeros((len(names),len(active),2))
    origins[0]=block_xy[active]
    for j,poly in enumerate(domains):
        centroid=poly.centroid
        if not poly.covers(centroid):centroid=poly.representative_point()
        origins[1,j]=centroid.coords[0]
        for k,direction in enumerate([(0,1),(1,0),(0,-1),(-1,0)],2):
            origins[k,j]=shift_inside(poly,origins[0,j],direction)
        origins[6:,j]=random_inside(poly,REPLICATES,rng)
    for case in origins:
        assert np.all(shapely.covers(domains,shapely.points(case)))
    print('Alternative origins ready:',origins.shape,flush=True)
    graph,xy,pairs,lengths,segments,tree,labels,network=build_network()
    lockers=json.loads((DATA/'lockers.json').read_text())
    source=snap(project([[r['longitude'],r['latitude']] for r in lockers]),tree,segments,lengths)
    config=baseline['config'];cap=config['primary_max_connector_m']
    included=source['connector']<=cap
    target=snap(origins.reshape(-1,2),tree,segments,lengths)
    distances,_=routed_distances(graph,pairs,source,target,included)
    distances=distances.reshape(len(names),len(active))
    connectors=target['connector'].reshape(len(names),len(active))
    resolved=(connectors<=cap)&np.isfinite(distances)
    threshold=config['primary_walking_speed_m_min']*config['primary_walking_minutes']
    covered=resolved & (distances<=threshold)
    state=np.where(~resolved,2,np.where(covered,1,0))
    w=weights[active];total=float(w.sum())
    group_total=np.bincount(membership[active],weights=w,minlength=len(groups))
    group_covered=np.array([np.bincount(membership[active],weights=w*c,minlength=len(groups)) for c in covered])
    group_pct=np.divide(100*group_covered,group_total,out=np.full_like(group_covered,np.nan),where=group_total>0)
    scenarios=[]
    for i,name in enumerate(names):
        value=float(w[covered[i]].sum());unknown=float(w[~resolved[i]].sum())
        scenarios.append({'origin':name,'covered_households_estimate':value,'covered_pct':100*value/total,
                          'unresolved_households':unknown,'unresolved_pct':100*unknown/total,
                          'beyond_threshold_households':float(w[resolved[i]&~covered[i]].sum()),
                          'household_weight_changing_coverage_vs_baseline':float(w[covered[i]!=covered[0]].sum())})
        assert abs(value+unknown+scenarios[-1]['beyond_threshold_households']-total)<1e-6
    assert abs(scenarios[0]['covered_households_estimate']-baseline['primary']['covered_households_estimate'])<1e-6
    baseline_low=(group_pct[0]<10)&(group_total>0)
    overlaps=[]
    for row in group_pct[1:]:
        low=(row<10)&(group_total>0)
        overlaps.append(float(np.count_nonzero(low&baseline_low)/np.count_nonzero(low|baseline_low)))
    valid=group_total>0
    ranges=np.zeros(len(groups));ranges[valid]=np.max(group_pct[:,valid],axis=0)-np.min(group_pct[:,valid],axis=0)
    group_rows=[]
    for g in np.flatnonzero(valid):
        group_rows.append({'geoid':groups[g],'households':float(group_total[g]),'baseline_coverage_pct':float(group_pct[0,g]),
                           'tested_min_coverage_pct':float(np.min(group_pct[:,g])),
                           'tested_max_coverage_pct':float(np.max(group_pct[:,g])),
                           'range_percentage_points':float(ranges[g]),
                           'always_zero_modeled_coverage':bool(np.all(group_covered[:,g]==0)),
                           'always_below_10pct':bool(np.all(group_pct[:,g]<10))})
    random_values=[r['covered_pct'] for r in scenarios[6:]]
    stability={'block_groups_with_households':int(valid.sum()),
               'baseline_groups_below_10pct':int(baseline_low.sum()),
               'groups_below_10pct_in_all_tested_origins':sum(r['always_below_10pct'] for r in group_rows),
               'groups_zero_coverage_in_all_tested_origins':sum(r['always_zero_modeled_coverage'] for r in group_rows),
               'groups_coverage_range_over_5pp':int(np.count_nonzero(ranges>5)),
               'groups_coverage_range_over_10pp':int(np.count_nonzero(ranges>10)),
               'min_low_coverage_group_set_jaccard':min(overlaps),
               'household_weight_in_blocks_that_change_covered_status_any_test':float(w[np.any(covered!=covered[0],axis=0)].sum()),
               'household_weight_changing_covered_status_any_test_pct':float(100*w[np.any(covered!=covered[0],axis=0)].sum()/total)}
    result={'status':'completed origin-location sensitivity; conditional access model',
            'block_sizes':sizes,'modeled_households':total,'seed':SEED,'random_replicates':REPLICATES,
            'scenarios':scenarios,'random_coverage_pct':{'min':min(random_values),'median':float(np.median(random_values)),'max':max(random_values)},
            'all_tested_coverage_pct':{'min':min(r['covered_pct'] for r in scenarios),'max':max(r['covered_pct'] for r in scenarios)},
            'neighborhood_stability':stability,
            'most_origin_sensitive_groups':sorted(group_rows,key=lambda r:-r['range_percentage_points'])[:10],
            'method':{'fixed_assumptions':{'speed_m_min':config['primary_walking_speed_m_min'],'minutes':config['primary_walking_minutes'],
                                         'max_connector_m':cap,'access':'All collected lockers assumed available; hours not enforced'},
                      'origin_cases':'Official Census interior point, geometric centroid (interior fallback), 80% toward the first N/E/S/W boundary, and 20 seeded uniform-in-area point sets',
                      'point_domains':'Intersection of each 2020 block and its assigned 2024 study block group; household weights held fixed'},
            'limitations':['Alternative points are stress tests, not measured homes or entrances',
                           'Random area sampling can place points in yards or non-residential parts of a housing-bearing block',
                           'Tested minima/maxima are neither rigorous bounds nor statistical confidence intervals',
                           'Household allocation, occupancy changes since 2020, access, hours and route safety remain unvalidated',
                           'This tests stability of area screening, not site rankings or investment returns'],
            'checks':['All city block geometries matched source IDs','Official points inside their block polygons',
                      'All shifted/random points stay in their block and study group','Household weights conserved in every case',
                      'Original-point case reproduces published baseline'],
            'inputs_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in [Path(__file__).resolve(),geo_path,ROOT/'data/processed/analysis/baseline/baseline.json']}}
    (OUT/'sensitivity.json').write_text(json.dumps(result,indent=2))
    (OUT/'neighborhood_stability.json').write_text(json.dumps(group_rows,indent=2))
    block_rows=[{'geoid':b['geoid'],'housing_units_2020':b['housing_units_2020'],
                 'short_dimension_m':float(sides[i,0]),'long_dimension_m':float(sides[i,1]),'polygon_area_m2':float(areas[i])}
                for i,b in enumerate(blocks)]
    (OUT/'block_sizes.json').write_text(json.dumps(block_rows,indent=2))
    render(result,sides[residential,1])
    print(json.dumps({'random_coverage_pct':result['random_coverage_pct'],'all_tested_coverage_pct':result['all_tested_coverage_pct'],
                      'neighborhood_stability':stability},indent=2))


def render(result,long_sides):
    os.environ.setdefault('MPLCONFIGDIR','/tmp/parcel-matplotlib')
    os.environ.setdefault('XDG_CACHE_HOME','/tmp/parcel-font-cache')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(9,4.5),layout='constrained')
    fig.get_layout_engine().set(rect=(0,.08,1,.92))
    ax.hist(long_sides[long_sides<=1000],bins=np.arange(0,1020,20),color='#287e8e')
    for value,label,color in [(np.median(long_sides),'Median','#dc5d34'),(np.percentile(long_sides,90),'90th percentile','#80508d')]:
        ax.axvline(value,color=color,label=f'{label}: {value:.0f} m')
    ax.set(xlabel='Long side of rotated bounding rectangle (meters)',ylabel='Blocks containing housing',
           title='Detroit Census block sizes: housing-bearing blocks')
    ax.legend();fig.text(.02,.005,f'{np.count_nonzero(long_sides>1000)} blocks over 1 km omitted from histogram; retained in analysis.',fontsize=8)
    fig.savefig(OUT/'block_sizes.png',dpi=150);plt.close(fig)
    labels=['Census point','Centroid','Toward north edge','Toward east edge','Toward south edge','Toward west edge','20 random point sets']
    values=[r['covered_pct'] for r in result['scenarios'][:6]]+[result['random_coverage_pct']['median']]
    fig,ax=plt.subplots(figsize=(9,4.5),layout='constrained')
    fig.get_layout_engine().set(rect=(0,.08,1,.92))
    ax.scatter(values,np.arange(7),color='#287e8e',zorder=3)
    ax.hlines(6,result['random_coverage_pct']['min'],result['random_coverage_pct']['max'],color='#287e8e',linewidth=4)
    ax.set_yticks(np.arange(7),labels);ax.invert_yaxis();ax.axvline(values[0],color='#dc5d34',linestyle='--',label='Original baseline')
    ax.set(xlabel='Modeled households within a 10-minute walk (%)',title='Does the point chosen inside a block change coverage?')
    ax.legend();fig.text(.02,.005,'All listed lockers assumed available; fixed 80 m/min and 75 m connection limit. Range is not a confidence interval.',fontsize=8)
    fig.savefig(OUT/'origin_sensitivity.png',dpi=150);plt.close(fig)
    sizes=result['block_sizes'];st=result['neighborhood_stability'];rv=result['random_coverage_pct'];extent=result['all_tested_coverage_pct']
    rows=''.join(f"<tr><td>{html.escape(r['origin'])}</td><td>{r['covered_pct']:.2f}%</td><td>{r['unresolved_pct']:.2f}%</td></tr>" for r in result['scenarios'])
    limits=''.join('<li>'+html.escape(t)+'</li>' for t in result['limitations'])
    page=f'''<!doctype html><html lang="en"><meta charset="utf-8"><title>Block size and location sensitivity</title>
<style>body{{font:16px system-ui;color:#263b47;max-width:1000px;margin:35px auto;padding:0 20px}}img{{max-width:100%}}table{{border-collapse:collapse;width:100%}}td,th{{padding:8px;border-bottom:1px solid #ddd;text-align:left}}.note{{background:#fff3d8;padding:16px}}</style>
<h1>Does one point adequately represent a Census block?</h1><p class="note">This checks the approximation in our existing conditional walking model. It does not validate actual household locations, public access, or site investment decisions.</p>
<h2>Citywide block sizes</h2><p>Matched all {sizes['city_blocks']:,} city Census blocks, including {sizes['blocks_containing_2020_housing_units']:,} containing 2020 housing units. Across housing-bearing blocks, median bounding dimensions are approximately <b>{sizes['short_dimension_m_housing_blocks']['median']:.0f} × {sizes['long_dimension_m_housing_blocks']['median']:.0f} meters</b>. The 90th-percentile long dimension is {sizes['long_dimension_m_housing_blocks']['p90']:.0f} m; {sizes['housing_blocks_longer_than_400m_pct']:.1f}% exceed 400 m.</p>
<img src="block_sizes.png" alt="Detroit block-size distribution"><h2>Origin-location stress test</h2>
<p>Keep the network, locker availability assumptions, household weights, speed and thresholds fixed. Move the point within each block: centroid, toward four edges, and 20 seeded uniform-area samples. All points stay inside the same block and study group. This tests geometric sensitivity rather than assuming those points are real homes.</p>
<p>Original coverage: <b>{result['scenarios'][0]['covered_pct']:.2f}%</b>. Across all tested point choices: <b>{extent['min']:.2f}–{extent['max']:.2f}%</b>. The 20 random cases range from {rv['min']:.2f}% to {rv['max']:.2f}%. These are scenario ranges, not statistical confidence intervals or worst-case bounds.</p>
<img src="origin_sensitivity.png" alt="Coverage by within-block point choice"><h2>Which areas stay poorly covered?</h2>
<p>Of {st['baseline_groups_below_10pct']} populated study groups below 10% coverage at baseline, {st['groups_below_10pct_in_all_tested_origins']} stay below 10% in every test. {st['groups_zero_coverage_in_all_tested_origins']} have no modeled covered households in every test. The minimum overlap (Jaccard) between baseline and alternative low-coverage sets is {100*st['min_low_coverage_group_set_jaccard']:.1f}%.</p>
<p>{st['groups_coverage_range_over_10pp']} areas vary by more than 10 percentage points. Those need closer origin/route review before local recommendations. Across the sampled origins, {st['household_weight_changing_covered_status_any_test_pct']:.1f}% of household weight belongs to blocks whose covered/not-covered indicator changes at least once.</p>
<details><summary>All point-choice scenarios</summary><table><tr><th>Origin choice</th><th>Modeled coverage</th><th>Unresolved</th></tr>{rows}</table></details>
<h2>Limits</h2><ul>{limits}</ul><p>Sources: Census TIGERweb 2020 block geometry, the frozen household allocation and OpenStreetMap network used in the baseline. Geometry and code hashes, checks, and per-area changes are saved with this report.</p></html>'''
    (OUT/'report.html').write_text(page)


if __name__=='__main__':main()
