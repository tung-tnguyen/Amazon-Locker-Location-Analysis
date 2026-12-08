"""Build the Markdown project report and publication figures from validated results."""
import hashlib
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch,Polygon,Patch
from matplotlib.lines import Line2D
import numpy as np

from locker_location.config import ROOT
from locker_location.pipeline import bundle

OUT=ROOT/'reports/figures'
RESULTS=ROOT/'data/processed/analysis'
C={'ink':'#172D3B','teal':'#087F83','orange':'#D96C22','gray':'#DCE4E9','purple':'#8872A6',
   'muted':'#536879','blue':'#3D6A92','paper':'#F5F8FA','line':'#D5DFE5'}
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':11,'axes.spines.top':False,
                     'axes.spines.right':False,'axes.labelcolor':C['ink'],'text.color':C['ink'],
                     'xtick.color':C['muted'],'ytick.color':C['muted'],'axes.edgecolor':C['line'],
                     'savefig.facecolor':'white','figure.facecolor':'white'})


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def heading(fig,title):
    fig.text(.055,.945,title,fontsize=20,fontweight='bold',va='top')
def save(fig,name):
    fig.savefig(OUT/name,dpi=180,bbox_inches='tight',pad_inches=.18);plt.close(fig)
def box(ax,x,y,w,h,text,color=C['paper'],size=11,edge='none'):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.012,rounding_size=0.012',
                               facecolor=color,edgecolor=edge,linewidth=1.2))
    ax.text(x+w/2,y+h/2,text,ha='center',va='center',fontsize=size,color=C['ink'])
def polygon(ax,geom,**kw):
    polys=geom['coordinates'] if geom['type']=='MultiPolygon' else [geom['coordinates']]
    for poly in polys:ax.add_patch(Polygon(poly[0],closed=True,**kw))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    source=bundle();base=read(RESULTS/'baseline/baseline.json');short=read(RESULTS/'candidates/shortlist.json')
    blocks=read(RESULTS/'baseline/block_coverage.json');publication=read(RESULTS/'publication.json')
    workflow=read(ROOT/'reports/validation/workflow.json');dbt=read(ROOT/'reports/validation/dbt_build.json')
    origin=read(ROOT/'reports/origin_sensitivity/sensitivity.json')
    if workflow['status']!='passed' or dbt['status']!='passed':raise ValueError('Validated engineering results required')
    if publication['status'] not in ('published','skipped_existing') or not workflow['reference_comparison'].startswith('passed'):
        raise ValueError('Published results and reference validation required')
    selected=read(source/'export_manifest.json')['inputs']
    if publication['inputs']!=selected or dbt['inputs']!=selected:
        raise ValueError('Report source versions do not match')
    for name in ('baseline_covered_households','additional_households','combined_coverage_pct'):
        if abs(float(publication[name])-float(workflow['metrics'][name]))>1e-6:
            raise ValueError('Workflow validation does not match published metrics')
    if abs(base['primary']['covered_households_estimate']-publication['baseline_covered_households'])>1e-6 or abs(short['primary']['incremental_households']-publication['additional_households'])>1e-6:
        raise ValueError('Analysis outputs do not match published results')
    for report in (base,short):
        for name,checksum in report['inputs_sha256'].items():
            if sha(ROOT/name)!=checksum:raise ValueError('Analysis source changed: '+name)
    p=base['primary'];portfolio=short['primary'];sites=short['shortlist'];total=p['modeled_households']
    gain=portfolio['incremental_households'];covered=p['covered_households_estimate'];unknown=p['unresolved_households']
    inventory=dbt['summary'];comparison=portfolio['naive_top_five_unique_households'];improvement=100*(gain/comparison-1)
    # Align the portfolio's active-block mask with the published baseline origins.
    with np.load(RESULTS/'candidates/primary_portfolio_coverage.npz') as data:
        indices=data['block_indices'];reached=data['additionally_reached'];weights=data['household_weights']
        if not np.allclose(weights,[blocks[i]['allocated_households'] for i in indices],rtol=0,atol=1e-7):raise ValueError('Portfolio block order mismatch')
        if abs(float(weights[reached].sum())-gain)>1e-6:raise ValueError('Portfolio map does not reconcile')
        new_mask=np.zeros(len(blocks),dtype=bool);new_mask[indices[reached]]=True
    # Area coverage and proposed sites.
    render_expansion_map(source,blocks,new_mask,sites)
    from locker_location.visualization.walking_route import build as build_walking_route
    walking_route=build_walking_route(OUT/'10_walking_route.png')
    # Site gains and equal-site-count comparison.
    fig=plt.figure(figsize=(11.8,5.8));heading(fig,'Site gains and portfolio comparison')
    left=fig.add_axes([.235,.24,.35,.60]);ys=np.arange(5)
    vals=[s['marginal_incremental_households'] for s in sites]
    left.barh(ys,vals,color=C['orange'],height=.58)
    left.set(yticks=ys,yticklabels=[f"{s['order']}. {s['name']}" for s in sites],xlim=(0,4300),xlabel='Additional modeled households')
    left.invert_yaxis();left.spines[['top','right','left']].set_visible(False)
    for y,value in zip(ys,vals):left.text(value+65,y,f'{value:,.0f}',va='center',fontweight='bold')
    right=fig.add_axes([.69,.27,.25,.54]);right.bar([0,1],[comparison,gain],color=[C['gray'],C['teal']],width=.6)
    right.set(xticks=[0,1],xticklabels=['Top individual\nscores','Overlap-aware\nportfolio'],ylim=(0,16000),ylabel='Unique additional households')
    right.spines[['top','right']].set_visible(False)
    for x,v in enumerate([comparison,gain]):right.text(x,v+350,f'{v:,.0f}',ha='center',fontweight='bold')
    right.text(.5,14800,f'+{improvement:.1f}% unique reach',ha='center',fontsize=12,fontweight='bold',color=C['teal'])

    save(fig,'03_portfolio_value.png')
    # Sensitivity of fixed and reselected portfolios.
    fig=plt.figure(figsize=(11.8,6));heading(fig,'Sensitivity')
    ax=fig.add_axes([.08,.25,.40,.59]);cases=[c for c in short['fixed_portfolio_sensitivity'] if c['access']=='all_collected']
    xs=np.arange(3);fixed=[c['fixed_primary_five_gain_households'] for c in cases];reselected=[c['reselected_gain_households'] for c in cases]
    ax.bar(xs-.18,np.array(fixed)/1000,width=.34,color=C['orange'],label='Keep recommended five')
    ax.bar(xs+.18,np.array(reselected)/1000,width=.34,color=C['gray'],label='Reselect under this speed')
    ax.set(xticks=xs,xticklabels=['60 m/min','80 m/min','100 m/min'],ylabel='Additional modeled households (thousands)',ylim=(0,19))
    for x,v in zip(xs,fixed):ax.text(x-.18,v/1000+.45,f'{v/1000:.1f}k',ha='center',fontsize=10)
    ax.legend(frameon=False,loc='upper left',fontsize=9)
    ax2=fig.add_axes([.66,.25,.29,.59]);flag=next(c for c in base['sensitivity'] if c['access_scenario']=='source_flag_false_only' and c['walking_speed_m_min']==80 and c['max_connector_m']==75)
    before=[p['covered_pct'],flag['covered_pct']];after=[portfolio['combined_coverage_pct'],next(c['fixed_primary_five_combined_coverage_pct'] for c in short['fixed_portfolio_sensitivity'] if c['access']=='source_flag_false_only' and c['speed_m_min']==80)]
    ax2.bar([0,1],before,color=C['teal'],width=.6,label='Existing network')
    ax2.bar([0,1],np.array(after)-before,bottom=before,color=C['orange'],width=.6,label='Same proposed five')
    ax2.set(xticks=[0,1],xticklabels=['All listed lockers\nassumed usable','Source flag\nfalse only'],ylim=(0,20),ylabel='Combined household coverage (%)')
    for x,v in enumerate(after):ax2.text(x,v+.5,f'{v:.2f}%',ha='center',fontweight='bold')
    ax2.legend(frameon=False,loc='upper left',fontsize=9)
    ax.set_title('Walking speed',fontsize=12,pad=12)
    ax2.set_title('Existing-locker access',fontsize=12,pad=12)
    save(fig,'04_sensitivity.png')
    # Example household allocation.
    fig=plt.figure(figsize=(11.8,4.4));heading(fig,'Household allocation')
    ax=fig.add_axes([.055,.10,.89,.72]);ax.set(xlim=(0,1),ylim=(0,1));ax.axis('off')
    box(ax,.015,.32,.25,.40,'ACS block group\n200 households',size=13)
    for y,units,households in [(.64,25,50),(.06,75,150)]:
        box(ax,.42,y,.26,.27,f'2020 Census block\n{units} housing units',size=12)
        box(ax,.77,y,.21,.27,f'{households} modeled\nhouseholds',color='#E1F1EF',size=12)
        ax.annotate('',(.41,y+.135),(.28,.52),arrowprops={'arrowstyle':'->','color':C['muted'],'lw':1.4})
        ax.annotate('',(.755,y+.135),(.695,y+.135),arrowprops={'arrowstyle':'->','color':C['teal'],'lw':1.4})
    save(fig,'05_household_method.png')
    # Candidate screening counts.
    fig=plt.figure(figsize=(11.8,5.2));heading(fig,'Candidate screening')
    ax=fig.add_axes([.35,.15,.57,.68]);labels=['Host map records','Inside Detroit','Category / identity eligible','After physical-site deduplication','After existing-locker proximity screen','Selected investigation sites']
    counts=[3035,2233,980,634,606,5]
    ax.barh(range(6),counts,color=[C['gray']]*5+[C['orange']],height=.57)
    ax.set(yticks=range(6),yticklabels=labels,xlim=(0,3450),xlabel='Records or candidate sites at each stage');ax.invert_yaxis();ax.spines[['top','right','left']].set_visible(False)
    for y,n in enumerate(counts):ax.text(n+45,y,f'{n:,}',va='center',fontweight='bold')

    save(fig,'06_candidate_screening.png')
    from locker_location.visualization.diagrams import build_diagrams
    build_diagrams(OUT)
    # Persist provenance and the exact numbers used by the narrative and charts.
    metrics={'analysis_run_id':publication['analysis_run_id'],'inputs':publication['inputs'],
      'report_builder_sha256':sha(Path(__file__)),
      'walking_route_example':walking_route,
      'figures_sha256':{p.name:sha(p) for p in sorted(OUT.glob('*.png'))},
      'modeled_households':total,'baseline_covered_households':covered,'additional_households':gain,
      'baseline_coverage_pct':p['covered_pct'],'combined_coverage_pct':portfolio['combined_coverage_pct'],
      'percentage_point_gain':portfolio['percentage_point_gain'],'unresolved_households':unknown,
      'naive_unique_gain_households':comparison,'overlap_aware_improvement_pct':improvement,
      'fixed_portfolio_speed_gain_min':min(fixed),'fixed_portfolio_speed_gain_max':max(fixed),
      'origin_sensitivity_min_pct':min(c['covered_pct'] for c in origin['scenarios']),
      'origin_sensitivity_max_pct':max(c['covered_pct'] for c in origin['scenarios']),
      'source_files_sha256':{str(path.relative_to(ROOT)):sha(path) for path in [RESULTS/'baseline/baseline.json',RESULTS/'baseline/block_coverage.json',RESULTS/'candidates/shortlist.json',RESULTS/'publication.json',ROOT/'reports/validation/workflow.json',ROOT/'reports/origin_sensitivity/sensitivity.json',ROOT/'locker_location/analysis/baseline.py',ROOT/'locker_location/visualization/walking_route.py']}}
    (OUT/'report_metrics.json').write_text(json.dumps(metrics,indent=2)+'\n')
    write_report(base,short,metrics,inventory,origin)
    print(json.dumps({'status':'created','report':'PROJECT_REPORT.md','figures':len(list(OUT.glob('*.png'))),'analysis_run_id':metrics['analysis_run_id']},indent=2))



def render_expansion_map(source,blocks,new_mask,sites):
    """Show estimated combined coverage by Census block group, as in the baseline."""
    from matplotlib.colors import Normalize
    from matplotlib.path import Path as PlotPath
    from matplotlib.patches import PathPatch
    from shapely import points
    from shapely.geometry import shape
    from shapely.geometry.polygon import orient
    from shapely.strtree import STRtree
    from locker_location.analysis.baseline import project

    features=read(source/'detroit_blockgroups.geojson')['features']
    geometries=[shape(feature['geometry']) for feature in features]
    group_ids=[feature['properties']['GEOID'] for feature in features]
    rows={row['geoid']:dict(row,additional_households=0.)
          for row in read(RESULTS/'baseline/neighborhood_coverage.json')}
    coordinates=np.array([[block['longitude'],block['latitude']] for block in blocks])
    block_indices,group_indices=STRtree(geometries).query(points(coordinates),predicate='within')
    if len(set(block_indices))!=len(blocks) or len(block_indices)!=len(blocks):
        raise ValueError('Each household point must match exactly one Census block group')
    for block_index,group_index in zip(block_indices,group_indices):
        if new_mask[block_index]:
            rows[group_ids[group_index]]['additional_households']+=blocks[block_index]['allocated_households']
    additional=sum(row['additional_households'] for row in rows.values())
    expected=read(RESULTS/'publication.json')
    if not np.isclose(additional,expected['additional_households'],rtol=0,atol=1e-6):
        raise ValueError('Area-level household gains do not match the published result')
    combined=sum(row['covered_households_estimate']+row['additional_households'] for row in rows.values())
    households=sum(row['allocated_households'] for row in rows.values())
    if not np.isclose(100*combined/households,expected['combined_coverage_pct'],rtol=0,atol=1e-7):
        raise ValueError('Area-level combined coverage does not match the published result')

    fig=plt.figure(figsize=(13.8,9));heading(fig,'Walking coverage with five proposed sites')
    ax=fig.add_axes([.035,.12,.70,.76])
    for group_id,geometry in zip(group_ids,geometries):
        row=rows.get(group_id,{})
        total=row.get('allocated_households',0)
        value=100*(row['covered_households_estimate']+row['additional_households'])/total if total>0 else None
        if value is not None and not 0<=value<=100+1e-7:
            raise ValueError('Invalid area coverage percentage')
        hatch='///' if total>0 and row['unresolved_households']>.2*total else None
        parts=[geometry] if geometry.geom_type=='Polygon' else list(geometry.geoms)
        for poly in parts:
            poly=orient(poly,sign=1.)
            vertices=[];codes=[]
            for ring in [poly.exterior,*poly.interiors]:
                coords=project(ring.coords)
                vertices.extend(coords)
                codes.extend([PlotPath.MOVETO]+[PlotPath.LINETO]*(len(coords)-2)+[PlotPath.CLOSEPOLY])
            ax.add_patch(PathPatch(PlotPath(vertices,codes),
                facecolor='#dedede' if value is None else plt.cm.viridis(value/100),
                edgecolor='#999999' if hatch else 'white',linewidth=.25,hatch=hatch,zorder=1))
    lockers=read(source/'lockers.json')
    city_lockers=[locker for locker in lockers if locker['within_detroit_city']]
    xy=project([[locker['longitude'],locker['latitude']] for locker in city_lockers])
    ax.scatter(xy[:,0],xy[:,1],s=60,facecolors='white',edgecolors=C['ink'],linewidths=1.2,zorder=4)
    for site in sites:
        x,y=project([[site['longitude'],site['latitude']]])[0]
        ax.scatter(x,y,s=300,color=C['orange'],edgecolor='white',linewidth=1.5,zorder=6)
        ax.text(x,y,str(site['order']),ha='center',va='center',color='white',weight='bold',fontsize=13,zorder=7)
    city=shape(read(source/'detroit_boundary.geojson')['features'][0]['geometry'])
    west,south,east,north=city.bounds
    limits=project([[west-.006,south-.004],[east+.006,north+.004]])
    ax.set_xlim(limits[0,0],limits[1,0]);ax.set_ylim(limits[0,1],limits[1,1])
    ax.set_aspect('equal');ax.set_axis_off()
    cax=fig.add_axes([.765,.27,.018,.54])
    colorbar=fig.colorbar(plt.cm.ScalarMappable(norm=Normalize(0,100),cmap='viridis'),cax=cax)
    colorbar.set_label('Estimated households within ten minutes (%)',fontsize=12,labelpad=10)
    colorbar.ax.tick_params(labelsize=11)
    handles=[Line2D([],[],marker='o',ls='',mfc='white',mec=C['ink'],markersize=9,label='Existing city locker'),
             Line2D([],[],marker='o',ls='',color=C['orange'],markersize=9,label='Proposed location'),
             Patch(facecolor='#dedede',label='Excluded or no estimated households'),
             Patch(facecolor='white',edgecolor='#999999',hatch='///',label='More than 20% of households unassessed')]
    fig.legend(handles=handles,loc='lower left',bbox_to_anchor=(.045,.035),ncol=2,frameon=False,fontsize=11)
    for index,site in enumerate(sites):
        y=.78-index*.135
        name=site['name'].replace('La Mexicana Supermercado','La Mexicana\nSupermercado').replace('Trumbull & Selden Market','Trumbull & Selden\nMarket')
        fig.text(.845,y,f"{site['order']}  {name}",fontsize=12,fontweight='bold',va='top')
        fig.text(.86,y-.055,f"+{site['marginal_incremental_households']:,.0f} households",fontsize=11,color=C['orange'],va='top')
    save(fig,'02_expansion_map.png')


def write_report(base,short,m,inventory,origin):
    rows=[]
    for c in short['shortlist']:
        rows.append(f"| {c['order']} | {c['name']} | {c['marginal_incremental_households']:,.0f} | {c['cumulative_incremental_households']:,.0f} |")
    text=f'''# Detroit Amazon Locker Location Study

## Context

Parcel lockers give customers a place to collect packages. When choosing new locations, a locker operator needs to know how many more households could walk to a locker and whether a proposed site would duplicate access already provided nearby.

This study compares possible locker locations in Detroit using public locker listings, Census data and walking routes.

**Which five additional locker sites would put the largest estimated number of additional households within a 10-minute walk of the network?**

## Summary

Under the study's walking and access assumptions, adding lockers at the five proposed sites would put an estimated **{m['additional_households']:,.0f} more households** within a 10-minute walk of the network. Across the **{m['modeled_households']:,.0f} estimated households** in the study area, coverage rises from **{m['baseline_coverage_pct']:.2f}% to {m['combined_coverage_pct']:.2f}%**, a **{m['percentage_point_gain']:.2f} percentage-point increase**.

Selecting the five sites together produces **{m['overlap_aware_improvement_pct']:.1f}% more additional household reach** than choosing the five highest individual scores, because overlapping reach is counted only once.

These sites should be investigated before deciding where to install lockers. Existing-locker access, host availability and walking connections need field checks. The household estimates describe potential walking access; they do not show how many people would use the lockers or how much revenue they would generate.

## Data

| Source | Purpose | Coverage |
| --- | --- | --- |
| Amazon public locator | Locker coordinates, addresses, access flags and hours | 41 overlapping searches; 91 unique regional lockers, including 28 inside Detroit |
| Census TIGERweb | City, block-group and block geography | 2024 boundaries; 14,357 blocks with 2020 population and housing counts |
| ACS via Census Reporter | Household estimates, housing characteristics and margins of error | 2020–2024 five-year estimates; 625 block groups; 17,558 city/block-group estimate rows |
| OpenStreetMap via BBBike | Streets, barriers and possible host businesses | 137,558 street ways, 3,035 host records and 12,856 barriers |


**What counts as a household?** A household is the people living in one occupied home, whether that is one person, a family or people sharing an apartment. It is not a count of individual people or Amazon customers.

**Why are the household counts estimated?** We do not have household addresses. Instead, we distribute Census household totals across small Census blocks using their housing-unit counts. Each block is represented by one point. If that point is within the walking limit, the model counts the households assigned to that block as covered. For example, a block assigned 50 households contributes 50 to the covered total when its point is within a 10-minute walk. This is what the report means by **modeled households**.

The study includes **621 block groups wholly inside Detroit**. Four that cross the boundary are excluded to avoid assigning all their households to the city. The locker inventory covers one operator and may be incomplete. Overlapping searches address the locator's result limit, but do not prove completeness. File modification times are used as collection-time proxies.

## Data engineering

### Pipeline

![Data engineering pipeline](reports/figures/07_pipeline.png)

Collection runs separately; Airflow coordinates ingestion, dbt transformations, exports and analysis.

Raw responses and downloads are saved with SHA-256 hashes. Ingestion validates coordinates, reconciles duplicate locker records, and loads the data into PostgreSQL/PostGIS. Source access flags are retained without treating them as proof of public access. Census years, variable definitions and missing values are preserved.

dbt then builds five staging views, two intermediate views and three analysis tables. These supply household weights, city lockers and study totals. Python reads a consistent database export to calculate routes and rank sites. Input versions and file/model-code hashes are recorded so each result can be traced to its sources.

Airflow runs six tasks: `ingest → dbt → export → baseline → shortlist → publish`. It allows one active run, with retries and task timeouts. Collection and household-origin stress tests run separately. The current workflow uses saved snapshots and has no recurring refresh. Ingestion uses ETL; dbt provides the ELT transformation step.

### Schema

![Source schema](reports/figures/08_source_schema.png)

**PK** marks a primary-key field and **FK** marks a foreign-key field; several fields can form one composite key. Solid arrows show enforced parent-to-child relationships. The diagram shows selected attributes and tables; file registries, staging and audit tables are omitted.

![Analysis schema](reports/figures/09_analysis_schema.png)

The analysis schema shows the prepared datasets and saved results. It connects household and locker data to each calculation run, its block coverage, selected sites and final KPIs. This makes the reported numbers traceable and available for Tableau without recalculating routes. **KEY** marks a row key checked by dbt, not an enforced database primary key. Dashed arrows show lineage through the Python analysis or the result view. Source IDs in `analysis_runs` are retained for lineage, not declared as source-table foreign keys.

Block coverage, selected sites and their parent analysis run are published in one transaction. Repeating the same publication skips existing rows. `analytics.latest_study_results` exposes the latest successful result; a later failed run leaves that publication available.

### Checks

**34 dbt checks**, **24 unit tests** and the complete **six-task Airflow run** pass. Checks cover keys, source versions, household totals, route logic, invalid weights and archive integrity. The database-backed analysis matches the reference results for every block's coverage/resolution status, total coverage, site order and portfolio gain. These checks verify the calculations, not physical access or commercial viability.

## Analysis

### Household estimates

Each 2020 Census block interior point is matched to its 2024 block group. The group's ACS household estimate is allocated in proportion to each block's housing units:

`block households = group households × block housing units / housing units across the group's study blocks`

![Household allocation](reports/figures/05_household_method.png)

In this example, a group has 200 households and 100 housing units. Blocks with 25 and 75 units receive weights of 50 and 150 households. This assumes uniform occupancy within the group. The points represent estimated household locations, not addresses; ACS margins of error are retained at the block-group level.

### Walking routes

Shared OpenStreetMap node IDs form a graph of **396,335 nodes and 507,366 edges**. Filtering accounts for pedestrian restrictions, sidewalks, private access, locked barriers and conditional access. We use **multi-source Dijkstra’s algorithm** to find each block point’s shortest route to an included locker, accounting for street-segment lengths and the point-to-network connections. Those straight-line connections approximate entrances and crossings.

The main case uses **10 minutes at 80 m/minute (800 m)**, with connections no longer than **75 m** at either end. It assumes listed lockers can be used and does not enforce opening hours. A point without a valid connection or route to an included locker is **unresolved**, rather than counted as unserved.

![Example walking route](reports/figures/10_walking_route.png)

This example reaches an Amazon Locker by a **{m['walking_route_example']['distance_m']:,.0f} m walking route**, compared with **{m['walking_route_example']['straight_line_distance_m']:,.0f} m in a straight line**. The estimated walk is **{m['walking_route_example']['walking_minutes']:.1f} minutes**, including the orange point-to-network connections; the block point represents estimated households, not a home address.

### Site selection

Candidates must be inside Detroit, have enough business identity, and fall into the fuel, convenience, supermarket, variety or grocery categories. Likely duplicate sites are merged. Sites within 100 m of an existing listed locker are excluded.

![Candidate screening](reports/figures/06_candidate_screening.png)

After screening, **606 sites** meet the 75 m network-connection limit; **594** add households in the main case. At each of five steps, the algorithm chooses the site with the largest remaining household gain. Households already covered by existing lockers or earlier selections are removed. Baseline-unresolved households are excluded from the main gain calculation.

## Results

The five sites add **{m['additional_households']:,.0f} households**, taking coverage from **{m['baseline_coverage_pct']:.2f}% to {m['combined_coverage_pct']:.2f}%**. The denominator is modeled study households, not Amazon customers or city market share.

![Proposed sites](reports/figures/02_expansion_map.png)

Colors show the estimated share of households within a ten-minute walk in each Census area after adding the five numbered locations; white circles mark existing city lockers. Gray areas are excluded or have no estimated households, and hatching marks areas where more than 20% of households have routes we could not assess.

| Order | Site | Additional households¹ | Cumulative gain |
| --- | --- | ---: | ---: |
{chr(10).join(rows)}

¹ Gain after accounting for existing coverage and earlier selections; figures are rounded. These businesses have not agreed to host a locker. Public listings support some names and addresses, but do not establish operating status, space or capacity.

![Site gains and portfolio comparison](reports/figures/03_portfolio_value.png)

Choosing the five highest individual scores adds **{m['naive_unique_gain_households']:,.0f} unique households** after overlap is removed. Selecting sites together adds **{m['additional_households']:,.0f}**, an improvement of **{m['overlap_aware_improvement_pct']:.1f}%**. Both options contain five sites; their actual costs may differ. Greedy selection does not guarantee the best possible five-site combination.

## Sensitivity and limitations

![Sensitivity](reports/figures/04_sensitivity.png)

The left chart keeps the same five sites and compares their gain with a portfolio reselected at each walking speed. The right chart holds speed at 80 m/minute and changes the existing-locker access assumption. Both use 10 minutes and a 75 m connection limit. These scenarios are not confidence intervals.

- **Walking speed:** the same five sites add **{m['fixed_portfolio_speed_gain_min']:,.0f}–{m['fixed_portfolio_speed_gain_max']:,.0f} households** at 60–100 m/minute. This retains about 92–100% of the gain from reselecting sites under each speed, assuming all collected lockers are usable. At 100 m/minute, only one of the original sites remains in the reselected portfolio.
- **Locker access:** restricting existing lockers to the source-flag-false subset reduces baseline coverage to **2.34%** and combined coverage to **7.15%**. That flag does not establish public access. Existing lockers need verification before a modeled gap is treated as an expansion opportunity.
- **Household locations:** 26 alternative origin choices, including 20 seeded random cases, produce baseline coverage of **{m['origin_sensitivity_min_pct']:.1f}%–{m['origin_sensitivity_max_pct']:.1f}%**. A typical block with housing measures about **97 × 222 m** using its minimum bounding rectangle. About **15.2%** of modeled households are in blocks longer than 400 m.
- **Unresolved routes:** about **{m['unresolved_households']:,.0f} households (2.31%)** remain unresolved in the main case.
- **Concentrated estimates:** roughly **72% of Sunoco's gain comes from three block points**. Their buildings, entrances and household weights need particular attention.

## Recommendation

Prioritize the five proposed locations for the next stage of expansion. Under the study assumptions, they could bring **{m['additional_households']:,.0f} additional households** within a ten-minute walk and raise coverage from **{m['baseline_coverage_pct']:.2f}% to {m['combined_coverage_pct']:.2f}%**.

Plan new locations together so that each locker reaches households the others do not. Accounting for overlap produced **{m['overlap_aware_improvement_pct']:.1f}% more additional household reach** than choosing the five highest individual scores, making this a useful approach for future expansion rounds as well.

Treat these five locations as a starting point for a wider network. Most study households would still be outside estimated ten-minute coverage, and the final choice of hosts should balance household reach with costs and expected parcel demand.
'''
    (ROOT/'PROJECT_REPORT.md').write_text(text)


if __name__=='__main__':main()
