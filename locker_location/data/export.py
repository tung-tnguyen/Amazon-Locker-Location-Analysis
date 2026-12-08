"""Export a consistent, hashed analysis input package from tested dbt relations."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

import psycopg
from psycopg.rows import dict_row

from locker_location.config import ROOT
from locker_location.database.server import SOCKET,PORT
from locker_location.transform import inputs,model_fingerprints

OUT=ROOT/'data/processed/analysis'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def export():
    selected=inputs(ROOT/'configs/parcel_analysis_inputs_v1.json')
    build=json.loads((ROOT/'reports/validation/dbt_build.json').read_text())
    if build['status']!='passed' or build['inputs']!=selected:raise ValueError('Build dbt successfully for these inputs first')
    if build.get('model_code_sha256')!=model_fingerprints():raise ValueError('dbt code changed; rebuild before exporting')
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.export-',dir=OUT) as temp:
        folder=Path(temp)
        def save(name,data):
            (folder/name).write_text(json.dumps(data,separators=(',',':'),allow_nan=False)+'\n')
        with psycopg.connect(host=str(SOCKET),port=PORT,dbname='locker_analytics',user='locker_transform',row_factory=dict_row) as conn:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            summary=conn.execute('SELECT * FROM analytics.mart_study_summary').fetchone()
            if any(summary[k]!=v for k,v in selected.items()):raise ValueError('dbt selection changed before export')
            areas=conn.execute("SELECT area_kind,geoid,attributes,public.ST_AsGeoJSON(geom,15)::jsonb as geometry FROM analytics.stg_areas WHERE area_kind IN ('city','block_group') ORDER BY geoid").fetchall()
            for kind,name in [('city','detroit_boundary.geojson'),('block_group','detroit_blockgroups.geojson')]:
                save(name,{'type':'FeatureCollection','features':[{'type':'Feature','properties':a['attributes'],'geometry':a['geometry']} for a in areas if a['area_kind']==kind]})
            blocks=conn.execute('SELECT block_geoid as geoid,public.ST_X(interior_point) as longitude,public.ST_Y(interior_point) as latitude,population as population_2020,housing_units as housing_units_2020,modeled_households::float8 as weight FROM analytics.mart_household_origins ORDER BY block_geoid').fetchall()
            save('household_origins.json',{b['geoid']:b.pop('weight') for b in blocks})
            save('detroit_blocks2020.json',blocks)
            lockers=conn.execute('SELECT locker_id as id,locker_name as name,longitude,latitude,source_restriction_flag as "source_isRestricted",public_access_status,city_label,postal_code,address,reported_hours as hours FROM analytics.stg_lockers ORDER BY locker_id::bigint').fetchall()
            city_ids={row['locker_id'] for row in conn.execute('SELECT locker_id FROM analytics.mart_city_lockers')}
            for row in lockers:
                row['verified_public_access']=None
                row['within_detroit_city']=row['id'] in city_ids
            save('lockers.json',lockers)
            demographics={}
            for d in conn.execute("SELECT geoid,variable_id,estimate::float8,margin_of_error::float8 FROM analytics.stg_demographics WHERE area_kind='block_group'"):
                demographics.setdefault(d['geoid'],{})[d['variable_id']]=d
            neighborhoods=[]
            for a in areas:
                if a['area_kind']!='block_group':continue
                d=demographics[a['geoid']]
                def value(key):return d[key]['estimate']
                def ratio(n,d):return round(100*n/d,2) if n is not None and d else None
                multi=[value('B25024'+f'{i:03d}') for i in range(4,10)]
                n={'geoid':a['geoid'],'whole_blockgroup_within_city':a['attributes']['whole_blockgroup_within_city'],
                   'population':value('B01003001'),'households':value('B11001001'),
                   'households_margin_of_error':d['B11001001']['margin_of_error'],
                   'housing_units':value('B25001001'),'vacant_units':value('B25002003'),
                   'renter_households':value('B25003003'),
                   'housing_units_in_buildings_with_2plus_units':sum(multi) if None not in multi else None}
                n.update(vacancy_pct=ratio(n['vacant_units'],n['housing_units']),
                         renter_household_pct=ratio(n['renter_households'],value('B25003001')),
                         multiunit_housing_pct=ratio(n['housing_units_in_buildings_with_2plus_units'],n['housing_units']))
                neighborhoods.append(n)
            save('neighborhoods.json',neighborhoods)
            for kind,name in [('street','streets.geojsonl'),('host','host_pois.geojsonl'),('barrier','barriers.geojsonl')]:
                with (folder/name).open('w') as stream,conn.cursor(name='map_export') as cursor:
                    cursor.execute('SELECT source_attributes,public.ST_AsGeoJSON(geom,15)::jsonb as geometry FROM analytics.stg_map_features WHERE feature_kind=%s ORDER BY osm_type,osm_id::bigint',(kind,))
                    for f in cursor:
                        stream.write(json.dumps({'type':'Feature','properties':f['source_attributes'],'geometry':f['geometry']},separators=(',',':'),allow_nan=False)+'\n')
        files={p.name:digest(p) for p in sorted(folder.iterdir())}
        model_code={str(p.relative_to(ROOT)):digest(p) for p in sorted((ROOT/'pipelines/dbt').rglob('*')) if p.is_file() and p.suffix in ('.sql','.yml') and not any(k in p.parts for k in ['target','logs','dbt_packages'])}
        manifest={'inputs':selected,'files':files,'dbt_model_code_sha256':model_code,
                  'exporter_sha256':digest(__file__),'source':'dbt models in project PostgreSQL; repeatable-read export',
                  'household_weights_source':'analytics.mart_household_origins'}
        identity=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        manifest['export_id']=identity;save('export_manifest.json',manifest)
        target=OUT/'inputs'/identity;target.parent.mkdir(exist_ok=True)
        if target.exists():
            if json.loads((target/'export_manifest.json').read_text())!=manifest:raise ValueError('Existing export manifest mismatch')
            for name,sha in files.items():
                if digest(target/name)!=sha:raise ValueError('Existing export file mismatch')
        else:shutil.move(str(folder),target)
        pointer=OUT/'current_export.json';temporary=pointer.with_suffix('.tmp')
        temporary.write_text(json.dumps({'export_id':identity,'path':str(target.relative_to(ROOT))},indent=2)+'\n');temporary.replace(pointer)
    print(json.dumps({'status':'exported','export_id':identity,'files':len(files)},indent=2))
    return target


if __name__=='__main__':export()
