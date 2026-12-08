CREATE TABLE parcel.dataset_snapshots (
 dataset_id text PRIMARY KEY CHECK(dataset_id ~ '^[0-9a-f]{64}$'),
 contract_version text NOT NULL,
 manifest jsonb NOT NULL CHECK(jsonb_typeof(manifest)='object'),
 registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','published')),
 published_at timestamptz,
 CHECK((status='published')=(published_at IS NOT NULL))
);
CREATE TABLE parcel.dataset_files (
 dataset_id text NOT NULL REFERENCES parcel.dataset_snapshots,
 source_role text NOT NULL,
 relative_path text NOT NULL,
 sha256 text NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
 byte_count bigint NOT NULL CHECK(byte_count>=0),
 PRIMARY KEY(dataset_id,source_role)
);
CREATE TABLE parcel.dataset_runs (
 run_id uuid PRIMARY KEY,
 dataset_id text NOT NULL REFERENCES parcel.dataset_snapshots,
 status text NOT NULL CHECK(status IN ('running','succeeded','failed','skipped_existing','abandoned')),
 started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 finished_at timestamptz,
 error_code text,
 counts jsonb NOT NULL DEFAULT '{}'::jsonb,
 CHECK((status='running')=(finished_at IS NULL))
);
CREATE TABLE parcel.geographic_areas (
 dataset_id text NOT NULL REFERENCES parcel.dataset_snapshots,
 area_kind text NOT NULL CHECK(area_kind IN ('city','block_group','census_block')),
 geoid text NOT NULL CHECK(geoid ~ '^[0-9]+$'),
 boundary_vintage integer NOT NULL,
 geom public.geometry(Geometry,4326) NOT NULL,
 attributes jsonb NOT NULL,
 PRIMARY KEY(dataset_id,area_kind,geoid),
 CHECK(public.ST_GeometryType(geom) IN ('ST_Polygon','ST_MultiPolygon')),
 CHECK(public.ST_IsValid(geom) AND NOT public.ST_IsEmpty(geom)),
 CHECK(public.ST_XMin(public.Box3D(geom))>=-180 AND public.ST_XMax(public.Box3D(geom))<=180
   AND public.ST_YMin(public.Box3D(geom))>=-90 AND public.ST_YMax(public.Box3D(geom))<=90)
);
CREATE INDEX geographic_areas_geom_idx ON parcel.geographic_areas USING gist(geom);
CREATE TABLE parcel.census_blocks (
 dataset_id text NOT NULL,
 geoid text NOT NULL,
 area_kind text NOT NULL DEFAULT 'census_block' CHECK(area_kind='census_block'),
 count_vintage integer NOT NULL DEFAULT 2020 CHECK(count_vintage=2020),
 population bigint NOT NULL CHECK(population>=0),
 housing_units bigint NOT NULL CHECK(housing_units>=0),
 interior_point public.geometry(Point,4326) NOT NULL,
 PRIMARY KEY(dataset_id,geoid),
 FOREIGN KEY(dataset_id,area_kind,geoid) REFERENCES parcel.geographic_areas,
 CHECK(public.ST_X(interior_point) BETWEEN -180 AND 180 AND public.ST_Y(interior_point) BETWEEN -90 AND 90)
);
CREATE INDEX census_blocks_point_idx ON parcel.census_blocks USING gist(interior_point);
CREATE TABLE parcel.demographic_variables (
 dataset_id text NOT NULL REFERENCES parcel.dataset_snapshots,
 table_id text NOT NULL,
 variable_id text NOT NULL,
 label text NOT NULL,
 table_title text NOT NULL,
 universe text NOT NULL,
 PRIMARY KEY(dataset_id,variable_id)
);
CREATE TABLE parcel.demographic_estimates (
 dataset_id text NOT NULL,
 area_kind text NOT NULL CHECK(area_kind IN ('city','block_group')),
 geoid text NOT NULL,
 release_id text NOT NULL CHECK(release_id='acs2024_5yr'),
 period_start integer NOT NULL DEFAULT 2020 CHECK(period_start=2020),
 period_end integer NOT NULL DEFAULT 2024 CHECK(period_end=2024),
 variable_id text NOT NULL,
 estimate numeric CHECK(estimate>=0 AND estimate<'Infinity'::numeric),
 margin_of_error numeric CHECK(margin_of_error>=0 AND margin_of_error<'Infinity'::numeric),
 PRIMARY KEY(dataset_id,release_id,geoid,variable_id),
 FOREIGN KEY(dataset_id,area_kind,geoid) REFERENCES parcel.geographic_areas,
 FOREIGN KEY(dataset_id,variable_id) REFERENCES parcel.demographic_variables
);
CREATE TABLE parcel.map_features (
 dataset_id text NOT NULL REFERENCES parcel.dataset_snapshots,
 feature_kind text NOT NULL CHECK(feature_kind IN ('street','host','barrier','locker')),
 osm_type text NOT NULL CHECK(osm_type IN ('node','way')),
 osm_id text NOT NULL CHECK(osm_id ~ '^[1-9][0-9]*$'),
 geom public.geometry(Geometry,4326) NOT NULL,
 tags jsonb NOT NULL CHECK(jsonb_typeof(tags)='object'),
 node_ids jsonb,
 source_attributes jsonb NOT NULL,
 PRIMARY KEY(dataset_id,feature_kind,osm_type,osm_id),
 CHECK(public.ST_IsValid(geom) AND NOT public.ST_IsEmpty(geom)),
 CHECK((feature_kind='street' AND public.ST_GeometryType(geom)='ST_LineString' AND jsonb_typeof(node_ids)='array')
    OR (feature_kind<>'street' AND public.ST_GeometryType(geom)='ST_Point' AND node_ids IS NULL)),
 CHECK(feature_kind<>'street' OR public.ST_NumPoints(geom)=jsonb_array_length(node_ids)),
 CHECK(public.ST_XMin(public.Box3D(geom))>=-180 AND public.ST_XMax(public.Box3D(geom))<=180
   AND public.ST_YMin(public.Box3D(geom))>=-90 AND public.ST_YMax(public.Box3D(geom))<=90)
);
CREATE INDEX map_features_geom_idx ON parcel.map_features USING gist(geom);
CREATE VIEW parcel.published_areas AS SELECT a.* FROM parcel.geographic_areas a
 JOIN parcel.dataset_snapshots s USING(dataset_id) WHERE s.status='published';
CREATE VIEW parcel.published_demographics AS SELECT d.* FROM parcel.demographic_estimates d
 JOIN parcel.dataset_snapshots s USING(dataset_id) WHERE s.status='published';
CREATE VIEW parcel.published_map_features AS SELECT f.* FROM parcel.map_features f
 JOIN parcel.dataset_snapshots s USING(dataset_id) WHERE s.status='published';
CREATE VIEW parcel.locker_city_membership AS
 SELECT l.snapshot_id AS locker_snapshot_id,a.dataset_id,l.locker_id,l.locker_name,a.geoid AS city_geoid
 FROM parcel.published_locker_observations l
 JOIN parcel.published_areas a ON a.area_kind='city'
   AND public.ST_Covers(a.geom,public.ST_SetSRID(public.ST_MakePoint(l.longitude,l.latitude),4326));
INSERT INTO parcel.schema_migrations(version) VALUES(2);
