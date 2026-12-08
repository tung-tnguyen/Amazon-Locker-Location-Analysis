"""Architecture and schema figures for the project report."""
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

INK='#172D3B'; BLUE='#E3EFF7'; ORANGE='#FCECDD'; GREEN='#E3F1E9'

def canvas(title,height=8):
    fig,ax=plt.subplots(figsize=(14,height));fig.subplots_adjust(left=.025,right=.975,top=.89,bottom=.04)
    fig.text(.035,.955,title,fontsize=20,weight='bold',va='top',color=INK)
    ax.set(xlim=(-1,101),ylim=(-1,101));ax.axis('off');return fig,ax

def node(ax,x,y,w,h,title,body,color=BLUE,dashed=False):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=.4,rounding_size=1',facecolor=color,edgecolor='#9BADB9',lw=1,linestyle='--' if dashed else '-'))
    ax.text(x+1.3,y+h-3,title,fontsize=11,weight='bold',color=INK,va='top')
    ax.text(x+1.3,y+h-9,body,fontsize=9.5,color=INK,va='top',linespacing=1.45)

def arrow(ax,start,end,label='',dashed=False):
    ax.annotate('',xy=end,xytext=start,arrowprops={'arrowstyle':'->','lw':1.35,'color':'#536879','linestyle':'--' if dashed else '-','connectionstyle':'arc3,rad=0'})
    if label:ax.text((start[0]+end[0])/2,(start[1]+end[1])/2+1,label,ha='center',fontsize=8.5,color=INK,bbox={'fc':'white','ec':'none','pad':1})

def save(fig,out,name):
    fig.savefig(out/name,dpi=180,bbox_inches='tight',pad_inches=.2);plt.close(fig)

def build_pipeline(out):
    fig,ax=plt.subplots(figsize=(16,7.2))
    fig.subplots_adjust(left=.025,right=.975,top=.85,bottom=.05)
    fig.text(.035,.955,'Data engineering pipeline',fontsize=28,weight='bold',va='top',color=INK)
    ax.set(xlim=(0,100),ylim=(-1,101));ax.axis('off')
    teal='#087F83';pale='#EDF5F7';border='#AEC5CC'

    def card(x,width,title,lines,fill=pale):
        ax.add_patch(FancyBboxPatch((x,52),width,42,
            boxstyle='round,pad=.2,rounding_size=1.1',facecolor=fill,edgecolor=border,lw=1.3))
        ax.plot([x+2,x+width-2],[91,91],color=teal,lw=3,solid_capstyle='round')
        ax.text(x+width/2,83,title,ha='center',va='center',fontsize=22,weight='bold',color=INK)
        ax.text(x+width/2,72,lines,ha='center',va='top',fontsize=16,color=INK,linespacing=1.65)

    # One direction through the core stages; storage is shared below them.
    ax.add_patch(FancyBboxPatch((26,22),73.5,75,
        boxstyle='round,pad=.25,rounding_size=1.4',facecolor='none',edgecolor=border,
        lw=1.5,linestyle=(0,(4,4))))
    card(1,20,'Sources','Amazon locator\nCensus / ACS\nOpenStreetMap',fill='#F3F6F8')
    card(28,21,'Ingest','Collect and validate\nJSON / spatial data\nLoad source tables')
    card(52,21,'Transform','10 dbt models\nHousehold weights\n34 data checks')
    card(76,21.5,'Serve','Versioned datasets\nHousehold / map data\nConsistent exports',fill='#E3F1E9')
    for left,right in [(21.4,27.6),(49.4,51.6),(73.4,75.6)]:
        ax.annotate('',xy=(right,73),xytext=(left,73),
                    arrowprops={'arrowstyle':'-|>','lw':2.2,'color':teal,'mutation_scale':20})

    ax.add_patch(FancyBboxPatch((28,25),69.5,19,
        boxstyle='round,pad=.2,rounding_size=1.0',facecolor='#DEEAEF',edgecolor=border,lw=1.2))
    ax.text(62.75,37,'Storage · PostgreSQL / PostGIS + local files',
            ha='center',va='center',fontsize=18,weight='bold',color=INK)
    ax.text(62.75,30,'data/raw → data/interim → data/processed',
            ha='center',va='center',fontsize=16,color=INK)

    ax.add_patch(FancyBboxPatch((1,0),96.5,16,
        boxstyle='round,pad=.2,rounding_size=1.0',facecolor='#F3F6F8',edgecolor=border,lw=1.2))
    ax.text(4,8,'Airflow',ha='left',va='center',fontsize=20,weight='bold',color=teal)
    ax.text(22,8,'Ingest → dbt → export   ·   Retries and run logs',
            ha='left',va='center',fontsize=17,color=INK)
    save(fig,out,'07_pipeline.png')



def schema_canvas(title,height):
    fig=plt.figure(figsize=(16,height))
    ax=fig.add_axes([0,0,1,1]);ax.set(xlim=(0,16),ylim=(0,height));ax.axis('off')
    ax.text(.3,height-.28,title,fontsize=28,weight='bold',color=INK,va='top')
    return fig,ax


def schema_table(ax,x,top,width,title,fields,header=INK):
    """A field per row, with key indicators in a separate column."""
    row_h=.40;header_h=.66;height=header_h+row_h*len(fields)
    bottom=top-height
    card=FancyBboxPatch((x,bottom),width,height,boxstyle='round,pad=0,rounding_size=.08',
                       facecolor='white',edgecolor='#B8CCD3',lw=1.3,zorder=3)
    ax.add_patch(card)
    from matplotlib.patches import Rectangle
    for index,(field,key) in enumerate(fields):
        y=top-header_h-(index+1)*row_h
        ax.add_patch(Rectangle((x,y),width,row_h,facecolor='#F1F6F8' if index%2==0 else 'white',
                               edgecolor='none',clip_path=card,zorder=4))
        ax.plot([x,x+width],[y,y],color='#E1EAEE',lw=.55,zorder=5)
        text=ax.text(x+.96,y+row_h/2,field,fontsize=18,fontfamily='DejaVu Sans Mono',
                     color=INK,va='center',zorder=6)
        if key:
            color={'PK':'#087F83','FK':'#3D6A92','PK/FK':'#17606C','KEY':'#77609A'}[key]
            ax.add_patch(FancyBboxPatch((x+.10,y+.065),.71,row_h-.13,
                         boxstyle='round,pad=.015,rounding_size=.045',facecolor=color,edgecolor='none',zorder=6))
            ax.text(x+.455,y+row_h/2,key,fontsize=12.8,weight='bold',color='white',ha='center',va='center',zorder=7)
    ax.add_patch(Rectangle((x,top-header_h),width,header_h,facecolor=header,edgecolor='none',clip_path=card,zorder=5))
    ax.text(x+.15,top-header_h/2,title,fontsize=20,weight='bold',color='white',va='center',zorder=6)
    ax.plot([x+.88,x+.88],[bottom,top-header_h],color='#D8E5E9',lw=.8,zorder=5)
    return {'left':x,'right':x+width,'top':top,'bottom':bottom,'center':x+width/2}


def schema_link(ax,start,end,label='',dashed=False,via=()):
    points=[start,*via,end]
    for a,b in zip(points[:-2],points[1:-1]):
        ax.plot([a[0],b[0]],[a[1],b[1]],color='#66818E',lw=1.7,
                linestyle='--' if dashed else '-',zorder=1)
    a,b=points[-2:]
    ax.annotate('',xy=b,xytext=a,arrowprops={'arrowstyle':'->','color':'#66818E','lw':1.7,
                'linestyle':'--' if dashed else '-','mutation_scale':17},zorder=1)
    if label:
        ax.text((a[0]+b[0])/2,(a[1]+b[1])/2+.08,label,fontsize=13,color='#536879',
                ha='center',va='bottom',bbox={'fc':'white','ec':'none','pad':2},zorder=2)


def build_schemas(out):
    fig,ax=schema_canvas('Source schema',14.2)
    left,middle,right=.3,5.65,11.0;w=4.7;top,second,third=13.0,8.65,4.3
    snaps=schema_table(ax,left,top,w,'source_snapshots',[
        ('snapshot_id','PK'),('contract_version',''),('status',''),('published_at',''),('manifest','')])
    datasets=schema_table(ax,middle,top,w,'dataset_snapshots',[
        ('dataset_id','PK'),('contract_version',''),('status',''),('published_at',''),('manifest','')])
    maps=schema_table(ax,right,top,w,'map_features',[
        ('dataset_id','PK/FK'),('feature_kind','PK'),('osm_type','PK'),('osm_id','PK'),('geom',''),('tags',''),('node_ids','')])
    lockers=schema_table(ax,left,second,w,'locker_observations',[
        ('snapshot_id','PK/FK'),('locker_id','PK'),('locker_name',''),('longitude',''),('latitude',''),('address',''),
        ('source_restriction_flag',''),('public_access_status','')])
    areas=schema_table(ax,middle,second,w,'geographic_areas',[
        ('dataset_id','PK/FK'),('area_kind','PK'),('geoid','PK'),('boundary_vintage',''),('geom',''),('attributes','')])
    variables=schema_table(ax,right,second,w,'demographic_variables',[
        ('dataset_id','PK/FK'),('variable_id','PK'),('table_id',''),('label',''),('universe','')])
    blocks=schema_table(ax,middle,third,w,'census_blocks',[
        ('dataset_id','PK/FK'),('geoid','PK/FK'),('area_kind','FK'),('population',''),('housing_units',''),('interior_point','')])
    estimates=schema_table(ax,right,third,w,'demographic_estimates',[
        ('dataset_id','PK/FK'),('release_id','PK'),('geoid','PK/FK'),('variable_id','PK/FK'),
        ('area_kind','FK'),('estimate',''),('margin_of_error','')])
    schema_link(ax,(snaps['center'],snaps['bottom']),(lockers['center'],lockers['top']),'1 : N')
    schema_link(ax,(datasets['center'],datasets['bottom']),(areas['center'],areas['top']),'1 : N')
    schema_link(ax,(datasets['right'],11.7),(maps['left'],11.7),'1 : N')
    schema_link(ax,(datasets['right'],10.55),(variables['left'],variables['top']),'1 : N')
    schema_link(ax,(areas['center'],areas['bottom']),(blocks['center'],blocks['top']),'1 : 0/1')
    schema_link(ax,(areas['right']-.35,areas['bottom']),(estimates['left']+.7,estimates['top']),'1 : N')
    schema_link(ax,(variables['center'],variables['bottom']),(estimates['center'],estimates['top']),'1 : N')
    save(fig,out,'08_source_schema.png')

    fig,ax=schema_canvas('Analysis schema',16)
    origins=schema_table(ax,.3,14.7,w,'mart_household_origins',[
        ('dataset_id','KEY'),('block_geoid','KEY'),('block_group_geoid',''),('interior_point',''),
        ('housing_units',''),('modeled_households',''),('allocation_status','')],header='#17606C')
    city=schema_table(ax,.3,10.6,w,'mart_city_lockers',[
        ('dataset_id','KEY'),('locker_snapshot_id','KEY'),('locker_id','KEY'),('city_geoid',''),
        ('longitude',''),('latitude',''),('source_restriction_flag','')],header='#17606C')
    summary=schema_table(ax,.3,6.5,w,'mart_study_summary',[
        ('dataset_id','KEY'),('locker_snapshot_id','KEY'),('city_geoid',''),('regional_lockers',''),
        ('city_lockers',''),('eligible_block_groups',''),('excluded_border_groups',''),('modeled_households','')],header='#17606C')
    runs=schema_table(ax,7.9,14.7,5.55,'analysis_runs',[
        ('analysis_run_id','PK'),('dataset_id',''),('locker_snapshot_id',''),('city_geoid',''),
        ('export_id',''),('manifest',''),('baseline',''),('shortlist',''),('published_at','')])
    coverage=schema_table(ax,middle,9.45,w,'block_coverage',[
        ('analysis_run_id','PK/FK'),('geoid','PK'),('modeled_households',''),('covered',''),
        ('route_resolved',''),('connector_m',''),('modeled_route_m','')])
    portfolio=schema_table(ax,right,9.45,w,'candidate_portfolio',[
        ('analysis_run_id','PK/FK'),('selection_order','PK'),('candidate_id',''),
        ('marginal_households',''),('cumulative_households',''),('details','')])
    latest=schema_table(ax,7.9,4.8,6,'latest_study_results (view)',[
        ('analysis_run_id',''),('dataset_id',''),('locker_snapshot_id',''),('city_geoid',''),
        ('published_at',''),('baseline_covered_households',''),('additional_households',''),('combined_coverage_pct','')],header='#3D6A92')
    schema_link(ax,(origins['right'],12.9),(runs['left'],12.9),dashed=True)
    schema_link(ax,(city['right'],8.65),(runs['left'],11.65),dashed=True,via=[(5.25,8.65),(5.25,11.65)])
    schema_link(ax,(summary['right'],4.5),(runs['left'],11.0),dashed=True,via=[(5.4,4.5),(5.4,11.0)])
    schema_link(ax,(9.0,runs['bottom']),(coverage['center'],coverage['top']),'1 : N')
    schema_link(ax,(12.4,runs['bottom']),(portfolio['center'],portfolio['top']),'1 : N')
    schema_link(ax,(runs['right'],12.3),(latest['right'],2.6),dashed=True,via=[(15.9,12.3),(15.9,2.6)])
    save(fig,out,'09_analysis_schema.png')


def build_diagrams(out):
    build_pipeline(out)
    build_schemas(out)
