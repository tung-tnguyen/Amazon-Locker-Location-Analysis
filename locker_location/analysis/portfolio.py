"""Screen public host proxies and select a conditional five-site investigation list."""

import argparse
import collections
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import sys
import time

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import Point,shape

from locker_location.config import ROOT
import locker_location.analysis.baseline as baseline_module
from locker_location.analysis.baseline import DATA,project,build_network,allocate_households,snap,routed_distances,allowed

OUT=ROOT/'data/processed/analysis/candidates'
CONFIG=ROOT/'configs/parcel_candidate_v1.json'
REVIEWS=ROOT/'configs/parcel_candidate_reviews_v1.json'
BASELINE_DIR=ROOT/'data/processed/analysis/baseline'


def normalize_text(value):
    return ' '.join(re.sub(r'[^\w\s]',' ',(value or '').casefold()).split())


def address_key(tags):
    number,street=normalize_text(tags.get('addr:housenumber')),normalize_text(tags.get('addr:street'))
    synonyms={'avenue':'ave','street':'st','road':'rd','boulevard':'blvd','drive':'dr','highway':'hwy',
              'north':'n','south':'s','east':'e','west':'w'}
    street=' '.join(synonyms.get(token,token) for token in street.split())
    return (number,street) if number and street else None


def screen_hosts(raw,city,config):
    included=[];audit=[]
    for feature in raw:
        p=feature['properties'];tags=p['tags'];xy=feature['geometry']['coordinates']
        key=f"{p['osm_type']}/{p['osm_id']}"
        reason=None
        if not city.covers(Point(xy)):reason='outside_detroit'
        elif tags.get('shop') not in config['shops'] and tags.get('amenity') not in config['amenities']:reason='outside_host_category_scope'
        elif not allowed(tags):reason='explicit_access_restriction'
        elif re.search(r'\b(former|permanently closed|closed permanently|demolished)\b',tags.get('name',''),re.I):reason='closure_indication_in_name'
        elif not (tags.get('name') or tags.get('brand') or address_key(tags)):reason='insufficient_business_identity'
        if reason:audit.append({'source_id':key,'status':'excluded','reason':reason});continue
        included.append({'candidate_id':key,'longitude':xy[0],'latitude':xy[1],
                         'name':tags.get('name') or tags.get('brand') or 'Unnamed '+(tags.get('shop') or tags.get('amenity')),
                         'category':'fuel' if tags.get('amenity')=='fuel' else tags.get('shop'),
                         'address':' '.join(x for x in [tags.get('addr:housenumber'),tags.get('addr:street')] if x),
                         'postal_code':tags.get('addr:postcode'),'reported_hours':tags.get('opening_hours'),
                         'tags':tags,'source_ids':[key],'merge_reasons':[],
                         'host_approval':None,'available_space':None,'operating_status_verified':False,
                         'installation_cost':None,'parcel_volume':None,'revenue':None})
    return included,audit


def deduplicate(records,config):
    xy=project([[r['longitude'],r['latitude']] for r in records]);parent=list(range(len(records)))
    reasons=collections.defaultdict(list)
    def find(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    def union(i,j,reason):
        a,b=find(i),find(j)
        if a!=b:parent[b]=a
        reasons[i].append(reason);reasons[j].append(reason)
    for i,j in sorted(cKDTree(xy).query_pairs(config['same_address_merge_distance_m'])):
        distance=float(np.linalg.norm(xy[i]-xy[j]));a,b=records[i],records[j]
        if distance<=config['coincident_merge_distance_m']:union(i,j,'coincident_map_points')
        elif address_key(a['tags']) is not None and address_key(a['tags'])==address_key(b['tags']):union(i,j,'same_address_nearby')
        elif distance<=config['same_name_merge_distance_m'] and normalize_text(a['name'])==normalize_text(b['name']):union(i,j,'same_name_nearby')
    clusters=collections.defaultdict(list)
    for i in range(len(records)):clusters[find(i)].append(i)
    output=[];audit=[]
    for members in clusters.values():
        def quality(i):
            r=records[i]
            return (-(bool(r['address'])+bool(r['reported_hours'])+bool(r['tags'].get('name'))),
                    not r['candidate_id'].startswith('node/'),r['candidate_id'])
        chosen=min(members,key=quality);record=dict(records[chosen])
        record['source_ids']=sorted(records[i]['candidate_id'] for i in members)
        record['merge_reasons']=sorted({reason for i in members for reason in reasons[i]})
        record['physical_identity_verified']=False
        output.append(record)
        for i in members:
            audit.append({'source_id':records[i]['candidate_id'],'canonical_id':record['candidate_id'],
                          'status':'kept' if i==chosen else 'merged','reason':record['merge_reasons']})
    return sorted(output,key=lambda r:r['candidate_id']),audit


def candidate_distances(graph,pairs,source,index,target,limit):
    """One source; bounded endpoint searches plus within-segment correction."""
    edge=source['edge'][index];a,b=pairs[edge]
    rows=dijkstra(graph,directed=False,indices=[a,b],limit=limit)
    ta,tb=pairs[target['edge']].T
    da=source['connector'][index]+source['along'][index]
    db=source['connector'][index]+source['remaining'][index]
    to_a=np.minimum(rows[0,ta]+da,rows[1,ta]+db)
    to_b=np.minimum(rows[0,tb]+da,rows[1,tb]+db)
    distances=np.minimum(to_a+target['along'],to_b+target['remaining'])+target['connector']
    same=target['edge']==edge
    distances[same]=np.minimum(distances[same],source['connector'][index]+target['connector'][same]+
                              np.abs(source['along'][index]-target['along'][same]))
    return distances


def greedy_select(coverage,weights,k):
    reached=np.zeros(coverage.shape[1],dtype=bool);selected=[];steps=[]
    for _ in range(min(k,len(coverage))):
        gains=coverage@(weights*~reached)
        if selected:gains[selected]=-np.inf
        index=int(np.argmax(gains))
        if gains[index]<=1e-8:break
        gained=coverage[index]&~reached
        selected.append(index);reached|=coverage[index]
        steps.append({'index':index,'marginal_households':float(weights[gained].sum()),
                      'cumulative_households':float(weights[reached].sum())})
    return selected,reached,steps


def main():
    global DATA,OUT,BASELINE_DIR
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',type=Path)
    parser.add_argument('--output-dir',type=Path,default=OUT)
    parser.add_argument('--baseline-dir',type=Path,default=BASELINE_DIR)
    args=parser.parse_args()
    if args.data_dir:
        DATA=args.data_dir.resolve();baseline_module.DATA=DATA
        if not (DATA/'household_origins.json').exists():raise ValueError('Database export is missing household weights')
    OUT=args.output_dir.resolve();BASELINE_DIR=args.baseline_dir.resolve()
    OUT.mkdir(parents=True,exist_ok=True);config=json.loads(CONFIG.read_text())
    baseline=json.loads((BASELINE_DIR/'baseline.json').read_text())
    for name,checksum in baseline['inputs_sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=checksum:raise ValueError('Baseline input changed: '+name)
    raw=[json.loads(line) for line in (DATA/'host_pois.geojsonl').open()]
    city=shape(json.loads((DATA/'detroit_boundary.geojson').read_text())['features'][0]['geometry'])
    scoped,audit=screen_hosts(raw,city,config)
    candidates,merge_audit=deduplicate(scoped,config)
    lockers=json.loads((DATA/'lockers.json').read_text());locker_xy=project([[r['longitude'],r['latitude']] for r in lockers])
    filtered=[]
    for row in candidates:
        distance=np.linalg.norm(project([[row['longitude'],row['latitude']]])-locker_xy,axis=1)
        row['nearest_listed_locker_m']=float(distance.min());row['nearest_listed_locker_id']=lockers[int(np.argmin(distance))]['id']
        if distance.min()<config['minimum_distance_from_listed_locker_m']:
            audit.append({'candidate_id':row['candidate_id'],'status':'excluded','reason':'within_100m_of_listed_locker'})
        else:filtered.append(row)
    near_removed=len(candidates)-len(filtered);candidates=filtered
    print('Screen:',len(scoped),'scoped records;',len(candidates),'after dedup and existing-locker screen',flush=True)
    graph,xy,pairs,lengths,segments,tree,labels,network=build_network()
    candidate_snap=snap(project([[r['longitude'],r['latitude']] for r in candidates]),tree,segments,lengths)
    cap=config['network_connector_limit_m']
    keep=np.flatnonzero(candidate_snap['connector']<=cap)
    for i,row in enumerate(candidates):
        row['connector_m']=float(candidate_snap['connector'][i])
        if i not in keep:audit.append({'candidate_id':row['candidate_id'],'status':'excluded','reason':'connector_over_limit'})
    connector_removed=len(candidates)-len(keep)
    candidates=[candidates[i] for i in keep];candidate_snap={k:v[keep] for k,v in candidate_snap.items()}
    blocks=json.loads((DATA/'detroit_blocks2020.json').read_text());neighborhoods=json.loads((DATA/'neighborhoods.json').read_text())
    features=json.loads((DATA/'detroit_blockgroups.geojson').read_text())['features']
    weights,membership,groups,polygons,allocation=allocate_households(blocks,neighborhoods,features,(DATA/'household_origins.json') if args.data_dir else None)
    active=np.flatnonzero(weights>0);w=weights[active]
    block_xy=project([[blocks[i]['longitude'],blocks[i]['latitude']] for i in active])
    target=snap(block_xy,tree,segments,lengths);locker_snap=snap(locker_xy,tree,segments,lengths)
    max_distance=max(config['walking_speeds_m_min'])*config['walking_minutes']
    matrix=np.full((len(candidates),len(active)),np.inf)
    started=time.monotonic()
    for i in range(len(candidates)):
        matrix[i]=candidate_distances(graph,pairs,candidate_snap,i,target,max_distance)
        if i%100==0:print('Scored',i,'/',len(candidates),'elapsed',round(time.monotonic()-started,1),'s',flush=True)
    np.savez_compressed(OUT/'candidate_route_distances.npz',distance_m=matrix,block_indices=active,
                        candidate_ids=np.array([r['candidate_id'] for r in candidates]))
    scenario_results=[];primary=None;primary_state=None;primary_coverage=None
    resolved_targets=target['connector']<=cap
    flags=np.array([r['source_isRestricted'] is False for r in lockers])
    case_cache={}
    for access in config['access_scenarios']:
        include=(locker_snap['connector']<=cap)&(np.ones(len(lockers),dtype=bool) if access=='all_collected' else flags)
        old_distances,_=routed_distances(graph,pairs,locker_snap,target,include)
        resolved=resolved_targets & np.isfinite(old_distances)
        for speed in config['walking_speeds_m_min']:
            threshold=speed*config['walking_minutes']
            old_covered=resolved&(old_distances<=threshold)
            eligible=resolved&(old_distances>threshold)
            coverage=(matrix<=threshold)&eligible
            scores=coverage@w
            selected,reached,steps=greedy_select(coverage,w,config['site_count'])
            naive=np.argsort(-scores,kind='stable')[:config['site_count']]
            naive_reached=np.any(coverage[naive],axis=0)
            base=float(w[old_covered].sum());gain=float(w[reached].sum());total=float(w.sum())
            result={'access':access,'speed_m_min':speed,'baseline_households':base,'baseline_pct':100*base/total,
                    'selected_ids':[candidates[i]['candidate_id'] for i in selected],
                    'incremental_households':gain,'combined_coverage_pct':100*(base+gain)/total,
                    'percentage_point_gain':100*gain/total,'greedy_steps':steps,
                    'naive_top_five_unique_households':float(w[naive_reached].sum()),
                    'naive_sum_individual_gains':float(scores[naive].sum()),
                    'all_candidates_with_positive_primary_gain':int(np.count_nonzero(scores>0))}
            assert not np.any(reached&old_covered)
            assert not np.any(reached&~resolved)
            assert gain<=float(w[eligible].sum())+1e-6
            case_cache[access,speed]=(old_covered,resolved,eligible,coverage)
            scenario_results.append(result)
            if access==config['primary_access'] and speed==config['primary_speed_m_min']:
                primary=result;primary_state=(selected,reached,steps,scores,old_covered,resolved);primary_coverage=coverage
    assert primary is not None
    if abs(primary['baseline_households']-baseline['primary']['covered_households_estimate'])>1e-6:
        raise ValueError('Baseline not reproduced')
    selected,reached,steps,scores,old_covered,resolved=primary_state
    primary_ids=set(primary['selected_ids']);fixed_results=[]
    for result in scenario_results:
        _,case_resolved,_,coverage=case_cache[result['access'],result['speed_m_min']]
        fixed=np.any(coverage[selected],axis=0)
        threshold=result['speed_m_min']*config['walking_minutes']
        possible_unresolved=(~case_resolved)&resolved_targets&np.any(matrix[selected]<=threshold,axis=0)
        fixed_results.append({'access':result['access'],'speed_m_min':result['speed_m_min'],
            'fixed_primary_five_gain_households':float(w[fixed].sum()),
            'fixed_primary_five_combined_coverage_pct':100*(result['baseline_households']+w[fixed].sum())/w.sum(),
            'reselected_gain_households':result['incremental_households'],
            'fixed_gain_pct_of_reselected_greedy':float(100*w[fixed].sum()/result['incremental_households']) if result['incremental_households']>0 else None,
            'shared_sites_with_primary':len(primary_ids&set(result['selected_ids'])),
            'baseline_unresolved_households_potentially_reached_excluded_from_gain':float(w[possible_unresolved].sum())})
    group_by_id={r['geoid']:r for r in neighborhoods}
    listing_reviews=json.loads(REVIEWS.read_text()) if REVIEWS.exists() else {'sites':{}}
    shortlist=[]
    for step,index in zip(steps,selected):
        row=dict(candidates[index]);mask=primary_coverage[index]
        shares=w[mask];contribution={}
        for block_i in np.flatnonzero(mask):
            gid=groups[membership[active[block_i]]]
            contribution[gid]=contribution.get(gid,0)+float(w[block_i])
        largest=float(shares.max()) if len(shares) else 0
        row.update(order=len(shortlist)+1,standalone_incremental_households=float(scores[index]),
                   marginal_incremental_households=step['marginal_households'],
                   cumulative_incremental_households=step['cumulative_households'],
                   contributing_block_points=int(mask.sum()),largest_single_block_households=largest,
                   largest_single_block_share_pct=100*largest/scores[index] if scores[index] else None,
                   contributing_block_groups=contribution,
                   listing_review=listing_reviews['sites'].get(row['candidate_id']),
                   high_household_moe_contribution_pct=100*sum(v for g,v in contribution.items()
                       if group_by_id[g]['households_margin_of_error']>=.5*group_by_id[g]['households'])/scores[index] if scores[index] else None,
                   top_three_block_share_pct=100*float(np.sort(shares)[-3:].sum())/scores[index] if scores[index] else None)
        shortlist.append(row)
    for i,row in enumerate(candidates):row['primary_standalone_incremental_households']=float(scores[i])
    np.savez_compressed(OUT/'primary_portfolio_coverage.npz',covered_before=old_covered,
                        additionally_reached=reached,block_indices=active,household_weights=w)
    summary={'status':'Conditional investigation shortlist; no host availability or investment return established',
        'config':config,'screening':{'map_records':len(raw),'inside_city_records':sum(city.covers(Point(f['geometry']['coordinates'])) for f in raw),
            'category_and_identity_eligible_records':len(scoped),'after_deduplication':len(filtered)+near_removed,
            'removed_near_existing_locker':near_removed,'removed_network_connector':connector_removed,
            'final_scored_sites':len(candidates),'primary_positive_gain_sites':int(np.count_nonzero(scores>0))},
        'primary':primary,'shortlist':shortlist,'scenario_results':scenario_results,'fixed_portfolio_sensitivity':fixed_results,
        'public_listing_review_date':listing_reviews.get('checked_on'),
        'financial':{'costs_or_site_revenues_obtained':False,'equal_site_count_assumed':True,
                     'payback_or_profit_estimated':False},
        'limitations':['Greedy selection is a heuristic; no proof of the best possible five-site combination',
             'Host map records may be stale; merged physical sites, entrances, parcel space, approvals and contracts need verification',
             'Modeled household points and occupancy weights remain approximate; concentrated gains need closer validation',
             'Public locker access, host availability, opening hours, capacity and competition from other operators are not verified',
             'Baseline-unresolved households are excluded from the main gain objective; their potential reach is separate',
             'Equal number of sites does not mean equal costs; no revenue, utilization or ROI is inferred'],
        'checks':['Published baseline reproduced','Portfolio gain excludes baseline-covered and unresolved weights',
                  'Household coverage counted once across sites','Merged records keep every source ID',
                  'Selected source IDs are distinct'],
        'inputs_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            [Path(__file__).resolve(),CONFIG,REVIEWS,DATA/'host_pois.geojsonl',BASELINE_DIR/'baseline.json']}}
    assert len(primary_ids)==len(selected)
    assert all(r['nearest_listed_locker_m']>=config['minimum_distance_from_listed_locker_m'] for r in shortlist)
    assert len(scoped)==len(merge_audit)
    (OUT/'shortlist.json').write_text(json.dumps(summary,indent=2))
    (OUT/'screening_audit.json').write_text(json.dumps({'screening':audit,'deduplication':merge_audit},indent=2))
    (OUT/'scored_candidates.json').write_text(json.dumps(candidates,indent=2))
    (OUT/'validation.json').write_text(json.dumps({'status':'passed','checks':summary['checks'],
        'synthetic_tests_command':'.venv/bin/python -m unittest tests/test_parcel_candidates.py',
        'not_verified':['Host approvals','Available space','Current operating status','Public access','Costs','Revenue','Global optimization']},indent=2))
    render(summary,polygons,groups,features,block_xy,w,reached,candidates)
    print(json.dumps({'screening':summary['screening'],'primary':primary,
                      'sites':[{k:r[k] for k in ['name','address','marginal_incremental_households']} for r in shortlist]},indent=2))


def render(summary,polygons,groups,features,block_xy,weights,reached,candidates):
    OUT=ROOT/'reports/candidates'
    OUT.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault('MPLCONFIGDIR','/tmp/parcel-matplotlib');os.environ.setdefault('XDG_CACHE_HOME','/tmp/parcel-font-cache')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.path import Path as PlotPath
    from matplotlib.patches import PathPatch
    from shapely.geometry.polygon import orient
    fig,ax=plt.subplots(figsize=(10,8),layout='constrained');fig.get_layout_engine().set(rect=(0,.08,1,.84))
    boundary=shape(json.loads((DATA/'detroit_boundary.geojson').read_text())['features'][0]['geometry'])
    parts=[boundary] if boundary.geom_type=='Polygon' else list(boundary.geoms)
    for part in parts:
        part=orient(part,1);vertices=[];codes=[]
        for ring in [part.exterior,*part.interiors]:
            p=project(ring.coords);vertices.extend(p);codes.extend([PlotPath.MOVETO]+[PlotPath.LINETO]*(len(p)-2)+[PlotPath.CLOSEPOLY])
        ax.add_patch(PathPatch(PlotPath(vertices,codes),facecolor='#f0f3f4',edgecolor='#637b82',linewidth=.8))
    ax.scatter(block_xy[reached,0],block_xy[reached,1],s=np.clip(weights[reached]/8,2,25),color='#26939a',alpha=.6,label='Additional modeled household block points')
    for row in summary['shortlist']:
        point=project([[row['longitude'],row['latitude']]])[0]
        ax.scatter(*point,s=60,c='#e57534',edgecolors='black',zorder=3)
        ax.annotate(str(row['order']),point,xytext=(5,5),textcoords='offset points',weight='bold',fontsize=11)
    ax.autoscale();ax.set_aspect('equal');ax.set_axis_off();ax.legend(loc='lower left',fontsize=8)
    ax.set_title('Five candidate host locations for investigation\nOverlap-aware greedy selection · conditional 10-minute access',fontsize=13)
    fig.text(.02,.01,'Dots represent allocated household weights, not known home addresses. Host approval, access and costs are unverified.',fontsize=8)
    fig.savefig(OUT/'shortlist_map.png',dpi=160);plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,4),layout='constrained')
    steps=summary['primary']['greedy_steps'];values=[r['cumulative_households'] for r in steps]
    ax.plot(range(1,len(values)+1),values,marker='o',color='#26939a');ax.set_xticks(range(1,len(values)+1))
    ax.set(xlabel='Number of selected sites',ylabel='Additional modeled households',title='Coverage gain after accounting for overlap');ax.set_ylim(bottom=0)
    fig.savefig(OUT/'portfolio_gain.png',dpi=160);plt.close(fig)
    rows=''.join(f"<tr><td>{r['order']}</td><td>{html.escape(r['name'])}<br>{html.escape((r.get('listing_review') or {}).get('address_for_review') or r['address'] or 'Address missing')}</td>"
                 f"<td>{r['standalone_incremental_households']:,.0f}</td><td>{r['marginal_incremental_households']:,.0f}</td>"
                 f"<td>{r['largest_single_block_share_pct']:.1f}%</td><td>{html.escape(r['reported_hours'] or 'Not recorded')}</td></tr>" for r in summary['shortlist'])
    sensitivity=''.join(f"<tr><td>{html.escape(r['access'])}</td><td>{r['speed_m_min']}</td><td>{r['fixed_primary_five_gain_households']:,.0f}</td>"
                        f"<td>{r['shared_sites_with_primary']}/5</td><td>{r['fixed_gain_pct_of_reselected_greedy']:.1f}%</td></tr>" for r in summary['fixed_portfolio_sensitivity'])
    review_rows=''
    for row in summary['shortlist']:
        review=row.get('listing_review')
        if review:
            links=' · '.join(f'<a href="{html.escape(url,quote=True)}">Source {i+1}</a>' for i,url in enumerate(review['sources']))
            review_rows+=f"<tr><td>{html.escape(row['name'])}</td><td>{html.escape(review['finding'])}</td><td>{links}</td></tr>"
    limits=''.join('<li>'+html.escape(s)+'</li>' for s in summary['limitations'])
    p=summary['primary'];s=summary['screening']
    page=f'''<!doctype html><html lang="en"><meta charset="utf-8"><title>Detroit locker candidate shortlist</title>
<style>body{{font:16px system-ui;max-width:1050px;margin:35px auto;padding:0 20px;color:#263b47}}img{{max-width:100%}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:10px;border-bottom:1px solid #ddd;text-align:left}}.note{{padding:16px;background:#fff1d4}}li{{margin:8px 0}}</style>
<h1>Five candidate hosts for further investigation</h1><p class="note">Hypothetical expansion scenario. These are public map locations, not approved installations. Operations, access, space, cost and revenue are unverified. The greedy selection is not proven globally optimal.</p>
<h2>Screening</h2><p>Started with {s['inside_city_records']:,} city map records. The commercial category/identity screen retained {s['category_and_identity_eligible_records']:,}; deduplication left {s['after_deduplication']:,}. Removed {s['removed_near_existing_locker']} sites within 100 m of a listed locker and {s['removed_network_connector']} with long network connectors. Scored {s['final_scored_sites']} site proxies; {s['primary_positive_gain_sites']} add positive primary coverage.</p>
<h2>Conditional primary result</h2><p>With all collected existing lockers assumed available, 80 m/min walking speed, a 10-minute limit and connectors ≤75 m, the five sites add approximately <b>{round(p['incremental_households']/100)*100:,.0f} modeled households</b>. Coverage rises from {p['baseline_pct']:.1f}% to {p['combined_coverage_pct']:.1f}% (+{p['percentage_point_gain']:.1f} percentage points).</p>
<p>For comparison, the five largest standalone gains would reach {p['naive_top_five_unique_households']:,.0f} unique additional households. Simply summing their individual gains gives {p['naive_sum_individual_gains']:,.0f}, which double counts overlap.</p>
<table><tr><th>Selection order</th><th>Candidate host proxy</th><th>Standalone gain</th><th>Gain after earlier choices</th><th>Largest block's share of standalone gain</th><th>Map hours (not enforced)</th></tr>{rows}</table>
<p>The first site's top three blocks supply {summary['shortlist'][0]['top_three_block_share_pct']:.1f}% of its standalone gain. Prioritize the locations/entrances of those concentrated household weights for review before relying on that score.</p>
<img src="shortlist_map.png" alt="Candidate map"><img src="portfolio_gain.png" alt="Cumulative portfolio gain">
<h2>How selection works</h2><p>At each step, select the candidate reaching the largest remaining household weight. Already covered households are removed from subsequent gains. Primary gains exclude unresolved baseline routes. Potential reach into those unresolved areas is recorded separately in the JSON results.</p>
<p>Household allocation follows the accepted Census-block approximation. Site proxies with the same nearby address, nearby name, or coincident coordinates were merged with source lineage preserved. Hosts near existing lockers were excluded as a conservative co-location screen, not a rule about actual site suitability.</p>
<h2>Sensitivity</h2><p>Keep these five sites fixed and evaluate their gains under alternative assumptions; also rerun selection to see whether the same sites would be chosen. Source-flag-false is a sensitivity subset, not verified public access or a confidence bound.</p>
<table><tr><th>Existing-network scenario</th><th>Speed (m/min)</th><th>Fixed five: additional households</th><th>Sites shared with reselected five</th><th>Gain retained versus reselected greedy set</th></tr>{sensitivity}</table>
<p>Low site overlap can reflect several similarly scoring alternatives. The retained-gain column distinguishes changing addresses from changing modeled performance; the reselected set is another heuristic result, not a certified optimum.</p>
<h2>Public listing checks</h2><p>Checked {summary['public_listing_review_date']}. Address/listing corroboration is not proof of physical operation, locker-pad availability, public access or approval. External review details do not change frozen coordinates or numerical scores.</p><table><tr><th>Candidate</th><th>Finding</th><th>References</th></tr>{review_rows}</table>
<h2>Financial assessment</h2><p>Equal site count is the only budget assumption. Actual installation and operating costs, parcel volumes, revenue, profit and payback are unknown. Historical reference costs have not been treated as current quotes. The next business step is to verify host space/approval and obtain comparable costs before choosing investments.</p>
<h2>Limits and review needs</h2><ul>{limits}</ul><p>Source IDs, addresses, concentration of gain in individual blocks, exclusions, duplicate merges, route-distance inputs and scenario results are saved alongside this report.</p></html>'''
    (OUT/'report.html').write_text(page)


if __name__=='__main__':main()
