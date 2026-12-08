"""Reproducible offline DA baseline; see configs/parcel_baseline_v1.json.

Produces conditional walking-access estimates, diagnostics, maps, and a readable
HTML report. Does not rank new sites or label uncertain routes as proven gaps.
"""

import argparse
import collections
import sys
import hashlib
import html
import json
import math
import os
from pathlib import Path

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import shape
from scipy.sparse import coo_matrix, bmat, csr_matrix
from scipy.sparse.csgraph import dijkstra, connected_components

from locker_location.config import ROOT
DATA = ROOT/'data/interim/study'
DATABASE_WEIGHTS = None
OUT = ROOT/'data/processed/analysis/baseline'
CONFIG = ROOT/'configs/parcel_baseline_v1.json'
LON0, LAT0 = -83.1, 42.36
SX, SY = 111320*math.cos(math.radians(LAT0)), 111320
WALKABLE = {'footway','pedestrian','path','steps','living_street','residential','service',
            'unclassified','tertiary','tertiary_link','secondary','secondary_link','primary','primary_link','road'}
PATH_TYPES = {'footway','pedestrian','path','steps'}


def load(name): return json.loads((DATA/name).read_text())


def project(coords):
    return (np.asarray(coords,dtype=float)-[LON0,LAT0])*[SX,SY]


def allowed(tags):
    if tags.get('locked')=='yes' or tags.get('foot:conditional'):return False
    if tags.get('access:conditional') and tags.get('foot') not in {'yes','designated','permissive'}:return False
    if tags.get('foot') in {'no','private','use_sidepath'}: return False
    if tags.get('access') in {'private','no','customers','destination'}:
        return tags.get('foot') in {'yes','designated','permissive'}
    return True


def build_network():
    blocked=set()
    for line in (DATA/'barriers.geojsonl').open():
        p=json.loads(line)['properties'];t=p['tags']
        if not allowed(t) or t.get('barrier') in {'wall','fence','retaining_wall'}:
            blocked.add(p['osm_id'])
    node_lookup,coords,unique_edges={},[],{}
    counts=collections.Counter()
    def node(key,coordinate):
        if key not in node_lookup:
            node_lookup[key]=len(coords);coords.append(coordinate)
        else:
            existing=coords[node_lookup[key]]
            if existing!=coordinate: raise ValueError('Inconsistent coordinates for shared OSM node')
        return node_lookup[key]
    for line in (DATA/'streets.geojsonl').open():
        f=json.loads(line);p=f['properties'];t=p['tags'];h=t['highway']
        if h not in WALKABLE or t.get('area')=='yes': counts['excluded_type']+=1;continue
        if not allowed(t): counts['excluded_access']+=1;continue
        if h not in PATH_TYPES and t.get('sidewalk') in {'no','separate'}:
            counts['excluded_road_sidewalk_tag']+=1;continue
        if t.get('oneway:foot') in {'yes','1','-1'}:
            counts['excluded_pedestrian_oneway']+=1;continue
        ids=p['node_ids'];xy=f['geometry']['coordinates']
        for i in range(len(ids)-1):
            if ids[i] in blocked or ids[i+1] in blocked:
                counts['edges_at_blocked_nodes']+=1;continue
            if ids[i]==ids[i+1] or xy[i]==xy[i+1]:continue
            a,b=node(ids[i],xy[i]),node(ids[i+1],xy[i+1])
            unique_edges[tuple(sorted((a,b)))]=None
        counts['included_ways']+=1
    xy=project(coords);pairs=np.array(list(unique_edges),dtype=np.int64)
    lengths=np.linalg.norm(xy[pairs[:,0]]-xy[pairs[:,1]],axis=1)
    assert np.all(np.isfinite(lengths)) and np.all(lengths>0)
    graph=coo_matrix((np.tile(lengths,2),
                      (np.r_[pairs[:,0],pairs[:,1]],np.r_[pairs[:,1],pairs[:,0]])),shape=(len(xy),len(xy))).tocsr()
    segments=shapely.linestrings(xy[pairs]);tree=STRtree(segments)
    count,labels=connected_components(graph,directed=False)
    return graph,xy,pairs,lengths,segments,tree,labels,{'nodes':len(xy),'edges':len(pairs),
        'components':count,'largest_component_nodes':int(np.bincount(labels).max()),**dict(counts)}


def snap(coords,tree,segments,lengths):
    points=shapely.points(coords)
    edge=np.asarray(tree.nearest(points),dtype=np.int64)
    along=shapely.line_locate_point(segments[edge],points)
    projection=shapely.line_interpolate_point(segments[edge],along)
    return {'edge':edge,'along':np.asarray(along),'remaining':lengths[edge]-along,
            'connector':np.asarray(shapely.distance(points,projection))}


def routed_distances(graph,pairs,source,target,include):
    """Multi-source Dijkstra includes connector costs, with same-edge correction."""
    seeds={}
    same_edge=collections.defaultdict(list)
    for i in np.flatnonzero(include):
        edge=source['edge'][i];a,b=pairs[edge]
        for node,offset in ((a,source['along'][i]),(b,source['remaining'][i])):
            cost=source['connector'][i]+offset
            seeds[node]=min(seeds.get(node,math.inf),cost)
        same_edge[int(edge)].append(i)
    if not seeds:return np.full(len(target['edge']),np.inf),np.full(graph.shape[0],np.inf)
    n=graph.shape[0]
    seedrow=coo_matrix((list(seeds.values()),(np.zeros(len(seeds),dtype=int),list(seeds))),shape=(1,n)).tocsr()
    augmented=bmat([[graph,csr_matrix((n,1))],[seedrow,csr_matrix((1,1))]],format='csr')
    distances=dijkstra(augmented,directed=True,indices=n)[:n]
    a,b=pairs[target['edge']].T
    result=np.minimum(distances[a]+target['along'],distances[b]+target['remaining'])+target['connector']
    for i,edge in enumerate(target['edge']):
        for source_i in same_edge.get(int(edge),[]):
            result[i]=min(result[i],target['connector'][i]+source['connector'][source_i]+
                          abs(target['along'][i]-source['along'][source_i]))
    return result,distances


def allocate_households(blocks,neighborhoods,features,weights_path=None):
    rows={r['geoid']:r for r in neighborhoods}
    groups=[f['properties']['GEOID'] for f in features]
    polygons=np.array([shape(f['geometry']) for f in features],dtype=object)
    tree=STRtree(polygons)
    block_points=shapely.points([[b['longitude'],b['latitude']] for b in blocks])
    matches=tree.query(block_points,predicate='within')
    membership=np.full(len(blocks),-1,dtype=int)
    for block,group in zip(*matches):
        if membership[block]!=-1:raise ValueError('Ambiguous block-point membership')
        membership[block]=group
    housing=np.array([b['housing_units_2020'] for b in blocks],dtype=float)
    total_stock=np.bincount(membership[membership>=0],weights=housing[membership>=0],minlength=len(groups))
    households=np.array([rows[g]['households'] for g in groups],dtype=float)
    eligible=np.array([rows[g]['whole_blockgroup_within_city'] for g in groups])
    usable=eligible & (total_stock>0)
    weights=np.zeros(len(blocks))
    for group in np.flatnonzero(usable):
        selected=membership==group
        weights[selected]=households[group]*housing[selected]/total_stock[group]
        assert abs(weights[selected].sum()-households[group])<1e-7
    if weights_path is not None:
        supplied=json.loads(Path(weights_path).read_text())
        if set(supplied)!={b['geoid'] for b in blocks}:
            raise ValueError('Database household weights do not cover the block inventory')
        database_weights=np.array([supplied[b['geoid']] for b in blocks],dtype=float)
        if not np.isfinite(database_weights).all() or (database_weights<0).any():
            raise ValueError('Invalid database household weight')
        if not np.allclose(weights,database_weights,rtol=0,atol=1e-7):
            raise ValueError('Database household weights disagree with the accepted allocation')
        weights=database_weights
    metadata={'primary_wholly_in_city_blockgroups':int(eligible.sum()),
              'primary_wholly_in_city_households':float(households[eligible].sum()),
              'modeled_households':float(weights.sum()),
              'households_without_2020_housing_weights':float(households[eligible & ~usable].sum()),
              'excluded_border_blockgroups':int((~eligible).sum()),
              'blocks_without_unique_2024_blockgroup':int((membership<0).sum()),
              '2020_housing_units_without_group':float(housing[membership<0].sum())}
    return weights,membership,groups,polygons,metadata


def main():
    global DATA,OUT,DATABASE_WEIGHTS
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',type=Path)
    parser.add_argument('--output-dir',type=Path,default=OUT)
    args=parser.parse_args()
    if args.data_dir:
        DATA=args.data_dir.resolve()
        DATABASE_WEIGHTS=DATA/'household_origins.json'
        if not DATABASE_WEIGHTS.exists():raise ValueError('Database export is missing household weights')
    OUT=args.output_dir.resolve()
    OUT.mkdir(parents=True,exist_ok=True)
    config=json.loads(CONFIG.read_text())
    print('Building pedestrian graph...',flush=True)
    graph,xy,pairs,lengths,segments,tree,labels,network=build_network()
    print('Graph ready:',network['nodes'],'nodes',network['edges'],'edges',flush=True)
    blocks=load('detroit_blocks2020.json');neighborhoods=load('neighborhoods.json')
    features=load('detroit_blockgroups.geojson')['features'];lockers=load('lockers.json')
    weights,membership,groups,polygons,allocation=allocate_households(blocks,neighborhoods,features,DATABASE_WEIGHTS)
    block_xy=project([[b['longitude'],b['latitude']] for b in blocks])
    locker_xy=project([[r['longitude'],r['latitude']] for r in lockers])
    target=snap(block_xy,tree,segments,lengths);source=snap(locker_xy,tree,segments,lengths)
    flags_false=np.array([r['source_isRestricted'] is False for r in lockers])
    cases=[];primary=None;primary_details=None
    for access in config['access_scenarios']:
        access_mask=np.ones(len(lockers),dtype=bool) if access=='all_collected' else flags_false
        for cap in config['connector_limits_m']:
            include=access_mask & (source['connector']<=cap)
            distances,node_distances=routed_distances(graph,pairs,source,target,include)
            if include.any():
                straight=np.linalg.norm(block_xy[:,None,:]-locker_xy[include][None,:,:],axis=2).min(axis=1)
                assert np.all(distances[np.isfinite(distances)]+1e-6>=straight[np.isfinite(distances)])
            else:straight=np.full(len(blocks),np.inf)
            resolved=(target['connector']<=cap) & np.isfinite(distances)
            for speed in config['walking_speeds_m_min']:
                threshold=speed*config['primary_walking_minutes']
                covered=resolved & (distances<=threshold)
                distant=resolved & ~covered
                case={'access_scenario':access,'max_connector_m':cap,'walking_speed_m_min':speed,
                      'walking_minutes':config['primary_walking_minutes'],'threshold_m':threshold,
                      'included_locker_sources':int(include.sum()),
                      'included_city_lockers':sum(bool(a and r['within_detroit_city']) for a,r in zip(include,lockers)),
                      'modeled_households':float(weights.sum()),'covered_households_estimate':float(weights[covered].sum()),
                      'covered_pct':float(100*weights[covered].sum()/weights.sum()),
                      'resolved_beyond_threshold_households':float(weights[distant].sum()),
                      'unresolved_households':float(weights[~resolved].sum()),
                      'straight_line_within_threshold_households':float(weights[straight<=threshold].sum())}
                assert abs(case['covered_households_estimate']+case['resolved_beyond_threshold_households']+
                           case['unresolved_households']-weights.sum())<1e-6
                cases.append(case)
                if access==config['primary_access_scenario'] and cap==config['primary_max_connector_m'] and speed==config['primary_walking_speed_m_min']:
                    primary=case;primary_details=(covered,resolved,distances,straight,include)
    assert primary is not None
    # Assumption changes must obey mathematical invariants, not merely look plausible.
    lookup={(r['access_scenario'],r['max_connector_m'],r['walking_speed_m_min']):r for r in cases}
    for access in config['access_scenarios']:
        for cap in config['connector_limits_m']:
            series=[lookup[access,cap,s]['covered_households_estimate'] for s in config['walking_speeds_m_min']]
            assert all(a<=b+1e-6 for a,b in zip(series,series[1:]))
        for speed in config['walking_speeds_m_min']:
            series=[lookup[access,c,speed]['covered_households_estimate'] for c in config['connector_limits_m']]
            assert all(a<=b+1e-6 for a,b in zip(series,series[1:]))
    for cap in config['connector_limits_m']:
        for speed in config['walking_speeds_m_min']:
            assert lookup['all_collected',cap,speed]['covered_households_estimate']+1e-6>=lookup['source_flag_false_only',cap,speed]['covered_households_estimate']
    covered,resolved,distances,straight,include=primary_details
    by_id={r['geoid']:r for r in neighborhoods}
    group_rows=[]
    for i,gid in enumerate(groups):
        row=by_id[gid];mask=membership==i
        if not row['whole_blockgroup_within_city']:continue
        total=weights[mask].sum()
        group_rows.append({**row,'allocated_households':float(total),
            'covered_households_estimate':float(weights[mask & covered].sum()),
            'resolved_beyond_threshold_households':float(weights[mask & resolved & ~covered].sum()),
            'unresolved_households':float(weights[mask & ~resolved].sum()),
            'coverage_pct':float(100*weights[mask & covered].sum()/total) if total>0 else None})
    descriptions=[]
    for label,test in [('no_modeled_coverage',lambda r:r['covered_households_estimate']==0),
                       ('some_modeled_coverage',lambda r:r['covered_households_estimate']>0)]:
        selected=[r for r in group_rows if r['allocated_households']>0 and test(r)]
        hh=sum(r['households'] for r in selected);hu=sum(r['housing_units'] for r in selected)
        descriptions.append({'group':label,'blockgroups':len(selected),'households':hh,
             'renter_household_pct':100*sum(r['renter_households'] for r in selected)/hh if hh else None,
             'multiunit_housing_pct':100*sum(r['housing_units_in_buildings_with_2plus_units'] for r in selected)/hu if hu else None,
             'vacancy_pct':100*sum(r['vacant_units'] for r in selected)/hu if hu else None})
    # Source IDs and access flags remain in the review queue; none becomes verified by modeling.
    locker_review=[{**r,'connector_m':float(source['connector'][i]),
                    'included_in_primary_model':bool(include[i])} for i,r in enumerate(lockers)]
    inputs={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [Path(__file__).resolve(),CONFIG,DATA/'streets.geojsonl',DATA/'barriers.geojsonl',DATA/'lockers.json',
                      DATA/'detroit_blocks2020.json',DATA/'detroit_blockgroups.geojson',DATA/'neighborhoods.json',
                      DATA/'detroit_boundary.geojson']+([DATABASE_WEIGHTS,DATA/'export_manifest.json'] if DATABASE_WEIGHTS else [])}
    report={'status':'conditional baseline, not validated public coverage','config':config,'network':network,
            'allocation':allocation,'primary':primary,'sensitivity':cases,
            'neighborhood_comparison':descriptions,
            'source_household_moe_at_least_half_estimate':sum(r['households']>0 and
                r['households_margin_of_error']>=.5*r['households'] for r in group_rows),
            'inputs_sha256':inputs,'financial':{'site_usage_or_revenue_obtained':False,'forecast_produced':False},
            'limitations':['No locker has verified public access; access scenarios are not confidence bounds',
                'Hours, holiday closures, capacity, and actual usage are not modeled',
                'Households are allocated using older housing stock and a uniform-occupancy assumption within each block group',
                'Block interior points and straight connectors approximate household and entrance locations',
                'Crossings, barriers and gate access are incompletely mapped; road centerlines are a walking proxy',
                'A disconnected or distant connector is unresolved, not proof of no real walking route',
                'Scenario variation measures assumptions, not ACS sampling confidence intervals',
                'Coverage outside four border-crossing groups is withheld from the primary study area',
                'Only this operator inventory is represented; no parcel demand, sales or investment recommendation inferred']}
    (OUT/'baseline.json').write_text(json.dumps(report,indent=2))
    (OUT/'neighborhood_coverage.json').write_text(json.dumps(group_rows,indent=2))
    (OUT/'locker_access_review.json').write_text(json.dumps(locker_review,indent=2))
    point_rows=[{'geoid':r['geoid'],'longitude':r['longitude'],'latitude':r['latitude'],
                 'allocated_households':float(weights[i]),'covered':bool(covered[i]),'route_resolved':bool(resolved[i]),
                 'connector_m':float(target['connector'][i]),
                 'modeled_route_m':float(distances[i]) if np.isfinite(distances[i]) else None}
                for i,r in enumerate(blocks)]
    (OUT/'block_coverage.json').write_text(json.dumps(point_rows,indent=2))
    review_queue=[];chosen=set()
    for category,test in [('unresolved',lambda r:not r['route_resolved']),
                          ('near_threshold',lambda r:r['route_resolved'] and abs(r['modeled_route_m']-800)<=100),
                          ('long_connector',lambda r:r['route_resolved'] and r['connector_m']>25),
                          ('covered_example',lambda r:r['covered'])]:
        candidates=sorted((r for r in point_rows if r['allocated_households']>0 and test(r)),
                          key=lambda r:-r['allocated_households'])
        selected=0
        for r in candidates:
            if r['geoid'] in chosen:continue
            review_queue.append({**r,'review_category':category,'validation_complete':False})
            chosen.add(r['geoid']);selected+=1
            if selected==3:break
    (OUT/'route_review_queue.json').write_text(json.dumps(review_queue,indent=2))
    validation={'status':'passed','synthetic_test_command':'.venv/bin/python -m unittest tests/test_parcel_baseline.py',
                'runtime_checks':['Household allocation conserved within each modeled block group',
                                  'Covered + resolved beyond threshold + unresolved equals modeled denominator',
                                  'Network distances respect straight-line lower bounds',
                                  'Coverage does not fall as speed or connector allowance increases',
                                  'Adding source lockers cannot reduce coverage'],
                'not_verified':['Physical route safety','Public locker access','Actual occupied-home locations','Revenue or demand']}
    (OUT/'validation.json').write_text(json.dumps(validation,indent=2))
    render(report,polygons,groups,group_rows,lockers,locker_review,block_xy,weights,covered,resolved)
    print(json.dumps({'primary':primary,'allocation':allocation,'network':network},indent=2))


def render(report,polygons,groups,group_rows,lockers,review,block_xy,weights,covered,resolved):
    OUT=ROOT/'reports/baseline'
    OUT.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault('MPLCONFIGDIR',str(OUT/'matplotlib_cache'))
    os.environ.setdefault('XDG_CACHE_HOME',str(OUT/'font_cache'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PatchCollection
    from matplotlib.patches import Polygon as PlotPolygon
    from matplotlib.colors import Normalize
    group_map={r['geoid']:r for r in group_rows}
    fig,ax=plt.subplots(figsize=(10,9),layout='constrained')
    patches=[];colors=[]
    for gid,geom in zip(groups,polygons):
        parts=[geom] if geom.geom_type=='Polygon' else list(geom.geoms)
        value=group_map.get(gid,{}).get('coverage_pct')
        for poly in parts:
            # Draw polygons with holes using a compound path, preserving city enclaves.
            from matplotlib.path import Path as PlotPath
            from matplotlib.patches import PathPatch
            from shapely.geometry.polygon import orient
            poly=orient(poly,sign=1.)
            rings=[poly.exterior,*poly.interiors]
            vertices=[];codes=[]
            for ring in rings:
                v=project(ring.coords);vertices.extend(v);codes.extend([PlotPath.MOVETO]+[PlotPath.LINETO]*(len(v)-2)+[PlotPath.CLOSEPOLY])
            color='#dedede' if value is None else plt.cm.viridis(value/100)
            row=group_map.get(gid,{})
            hatch='///' if row.get('allocated_households',0)>0 and row['unresolved_households']>.2*row['allocated_households'] else None
            ax.add_patch(PathPatch(PlotPath(vertices,codes),facecolor=color,edgecolor='#999' if hatch else 'white',
                                   linewidth=.18,hatch=hatch))
    locker_xy=project([[r['longitude'],r['latitude']] for r in lockers])
    city=np.array([r['within_detroit_city'] for r in lockers]);flag=np.array([r['source_isRestricted'] is True for r in lockers])
    for mask,marker,label in [(city & ~flag,'o','City locker: source flag false'),(city & flag,'^','City locker: source flag true'),
                              (~city,'x','Surrounding locker')]:
        ax.scatter(locker_xy[mask,0],locker_xy[mask,1],s=24,marker=marker,c='#ef6c31',edgecolors='black' if marker!='x' else None,
                   linewidths=.5,label=label,zorder=4)
    ax.autoscale();ax.set_aspect('equal');ax.set_axis_off()
    fig.colorbar(plt.cm.ScalarMappable(norm=Normalize(0,100),cmap='viridis'),ax=ax,shrink=.65,
                 label='Modeled households within 10 minutes (%)')
    ax.legend(loc='lower left',fontsize=8,framealpha=.95)
    ax.set_title('Detroit locker walking-access baseline\nConditional availability · 80 m/min · connectors ≤75 m',fontsize=13)
    fig.text(.02,.005,'Gray: excluded/no allocated households. Hatching: over 20% unresolved. All locker access is unverified.\n'
             'ACS 2020–2024 households allocated using 2020 housing stock; OpenStreetMap routing approximation.',fontsize=8)
    # Focus on the study area, retaining a modest surrounding margin.
    city_geom=shape(load('detroit_boundary.geojson')['features'][0]['geometry'])
    west,south,east,north=city_geom.bounds
    lim=project([[west-.006,south-.004],[east+.006,north+.004]])
    ax.set_xlim(lim[0,0],lim[1,0]);ax.set_ylim(lim[0,1],lim[1,1])
    fig.savefig(OUT/'baseline_map.png',dpi=160);plt.close(fig)
    fig,ax=plt.subplots(figsize=(8,4),layout='constrained')
    for access,label in [('all_collected','All collected lockers assumed available'),
                         ('source_flag_false_only','Source flag false subset (not verified)')]:
        selected=[r for r in report['sensitivity'] if r['access_scenario']==access and r['max_connector_m']==75]
        ax.plot([r['walking_speed_m_min'] for r in selected],[r['covered_pct'] for r in selected],marker='o',label=label)
    ax.set(xlabel='Assumed walking speed (meters/minute)',ylabel='Modeled households covered (%)',
           title='10-minute access changes with assumptions');ax.set_ylim(bottom=0);ax.legend(fontsize=8)
    fig.savefig(OUT/'sensitivity.png',dpi=160);plt.close(fig)
    p=report['primary'];a=report['allocation']
    cases=''.join(f"<tr><td>{html.escape(r['access_scenario'])}</td><td>{r['max_connector_m']}</td><td>{r['walking_speed_m_min']}</td>"
                  f"<td>{r['covered_pct']:.1f}%</td><td>{r['covered_households_estimate']:,.0f}</td><td>{r['unresolved_households']:,.0f}</td></tr>" for r in report['sensitivity'])
    limits=''.join('<li>'+html.escape(x)+'</li>' for x in report['limitations'])
    descriptions=''.join(f"<tr><td>{html.escape(r['group'].replace('_',' '))}</td><td>{r['blockgroups']}</td>"
                         f"<td>{r['renter_household_pct']:.1f}%</td><td>{r['multiunit_housing_pct']:.1f}%</td><td>{r['vacancy_pct']:.1f}%</td></tr>"
                         for r in report['neighborhood_comparison'])
    page=f'''<!doctype html><html lang="en"><meta charset="utf-8"><title>Detroit locker access baseline</title>
<style>body{{font:16px system-ui;max-width:1050px;margin:35px auto;padding:0 20px;color:#253044}}h1,h2{{color:#183c47}}img{{max-width:100%}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:9px;border-bottom:1px solid #ddd;text-align:left}}.note{{background:#fff3d6;padding:16px}}li{{margin:8px 0}}</style>
<h1>Detroit locker walking-access baseline</h1><p class="note"><b>Conditional planning model.</b> No locker has independently verified public access. These results are not measured customer usage, revenue, or a recommendation to install lockers.</p>
<h2>Primary scenario</h2><p>Assuming collected lockers are available, a 10-minute walk at 80 m/min and connections no longer than 75 m gives <b>{p['covered_pct']:.1f}% modeled coverage</b>, or approximately <b>{round(p['covered_households_estimate']/100)*100:,.0f} households</b>.</p>
<p>The modeled denominator is {a['modeled_households']:,.0f} households in wholly in-city block groups. Four border-crossing groups are excluded. An additional {a['households_without_2020_housing_weights']:,.0f} households could not be allocated using the 2020 housing stock.</p>
<p>{p['resolved_beyond_threshold_households']:,.0f} modeled households are on resolved routes beyond the threshold; {p['unresolved_households']:,.0f} remain unresolved. Unresolved points must not be treated as proven coverage gaps.</p>
<img src="baseline_map.png" alt="Detroit conditional coverage by census block group"><h2>Method</h2>
<p>Each block group's ACS household estimate is distributed across 2020 Census block interior points, weighted by 2020 housing units. This assumes uniform occupancy within the block group. A filtered OpenStreetMap network supplies route lengths, including modeled connectors to roads or paths. Each household weight is counted once across the complete source network.</p>
<p>A connector is the modeled straight link from a locker or Census block point to the nearest eligible street/path segment. It may cross unmapped obstacles; the connector limits are sensitivity assumptions, not validated entrance distances.</p>
<p>Nearby suburban lockers are included where they can serve the study area. Opening hours are not enforced. Flag-false results are a sensitivity subset, not verified-public coverage. Source margins of error are retained; no statistical confidence interval for coverage is claimed.</p>
<h2>Sensitivity</h2><img src="sensitivity.png" alt="Coverage sensitivity to walking speed and access scenario">
<table><tr><th>Access scenario</th><th>Connector cap (m)</th><th>Speed (m/min)</th><th>Coverage</th><th>Households (modeled)</th><th>Unresolved</th></tr>{cases}</table>
<h2>Descriptive neighborhood comparison</h2><p>Groups describe whether any allocated household points are covered in the primary scenario. No modeled coverage can include unresolved routes. These differences do not establish parcel demand or causes.</p>
<table><tr><th>Neighborhood group</th><th>Areas</th><th>Renter households</th><th>Multi-unit housing</th><th>Vacant units</th></tr>{descriptions}</table>
<h2>Review before recommendations</h2><p>The accompanying <a href="../../data/processed/analysis/baseline/locker_access_review.json">locker access review</a> retains every source flag and reported schedule. A <a href="../../data/processed/analysis/baseline/route_review_queue.json">12-point route review queue</a> samples unresolved, near-threshold, long-connector, and covered cases, favoring points with larger household weights within each category. No physical review is claimed.</p>
<h2>Limits and next decisions</h2><ul>{limits}</ul><p>Next: verify access and sample route connectors, then review large apparent gaps. Financial assessment requires comparable current site costs and usage evidence; historical reference costs are not substituted for these inputs.</p>
<p>Sources: collected Amazon locator responses, ACS estimates republished by Census Reporter, Census TIGERweb boundaries and block counts, OpenStreetMap contributors via BBBike. Input checksums, configuration, neighborhood results, and locker review queues accompany this report.</p></html>'''
    (OUT/'baseline_report.html').write_text(page)


if __name__=='__main__':main()
