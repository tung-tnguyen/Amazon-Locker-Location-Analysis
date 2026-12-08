CREATE TABLE parcel.schema_migrations (
    version integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE parcel.source_snapshots (
    snapshot_id text PRIMARY KEY CHECK(snapshot_id ~ '^[0-9a-f]{64}$'),
    contract_version text NOT NULL,
    manifest jsonb NOT NULL CHECK(jsonb_typeof(manifest)='object'),
    registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','published')),
    published_at timestamptz,
    CHECK((status='published') = (published_at IS NOT NULL))
);
CREATE TABLE parcel.source_files (
    snapshot_id text NOT NULL REFERENCES parcel.source_snapshots,
    file_name text NOT NULL,
    sha256 text NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
    byte_count bigint NOT NULL CHECK(byte_count>=0),
    collected_at timestamptz NOT NULL CHECK(isfinite(collected_at)),
    timestamp_basis text NOT NULL CHECK(timestamp_basis='source_file_mtime_proxy'),
    PRIMARY KEY(snapshot_id,file_name)
);
CREATE TABLE parcel.ingestion_runs (
    run_id uuid PRIMARY KEY,
    snapshot_id text NOT NULL REFERENCES parcel.source_snapshots,
    status text NOT NULL CHECK(status IN ('running','succeeded','failed','skipped_existing','abandoned')),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    error_code text,
    counts jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE(run_id,snapshot_id),
    CHECK((status='running')=(finished_at IS NULL))
);
CREATE TABLE parcel.staging_records (
    run_id uuid NOT NULL,
    snapshot_id text NOT NULL,
    file_name text NOT NULL,
    record_ordinal integer NOT NULL CHECK(record_ordinal>0),
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
    PRIMARY KEY(run_id,file_name,record_ordinal),
    FOREIGN KEY(run_id,snapshot_id) REFERENCES parcel.ingestion_runs(run_id,snapshot_id),
    FOREIGN KEY(snapshot_id,file_name) REFERENCES parcel.source_files
);
CREATE TABLE parcel.locker_observations (
    snapshot_id text NOT NULL REFERENCES parcel.source_snapshots,
    locker_id text NOT NULL CHECK(locker_id ~ '^[1-9][0-9]*$'),
    locker_name text NOT NULL CHECK(length(btrim(locker_name))>0),
    longitude double precision NOT NULL CHECK(longitude BETWEEN -180 AND 180),
    latitude double precision NOT NULL CHECK(latitude BETWEEN -90 AND 90),
    address jsonb NOT NULL CHECK(jsonb_typeof(address)='array'),
    city_label text,
    postal_code text,
    reported_hours jsonb NOT NULL CHECK(jsonb_typeof(reported_hours)='array'),
    source_restriction_flag boolean,
    public_access_status text NOT NULL DEFAULT 'unverified' CHECK(public_access_status='unverified'),
    collected_first_at timestamptz NOT NULL CHECK(isfinite(collected_first_at)),
    collected_last_at timestamptz NOT NULL CHECK(isfinite(collected_last_at)),
    CHECK(collected_first_at<=collected_last_at),
    PRIMARY KEY(snapshot_id,locker_id)
);
CREATE TABLE parcel.observation_sources (
    snapshot_id text NOT NULL,
    locker_id text NOT NULL,
    file_name text NOT NULL,
    record_ordinal integer NOT NULL CHECK(record_ordinal>0),
    PRIMARY KEY(snapshot_id,file_name,record_ordinal),
    FOREIGN KEY(snapshot_id,locker_id) REFERENCES parcel.locker_observations,
    FOREIGN KEY(snapshot_id,file_name) REFERENCES parcel.source_files
);
CREATE VIEW parcel.published_locker_observations AS
SELECT o.* FROM parcel.locker_observations o
JOIN parcel.source_snapshots s USING(snapshot_id) WHERE s.status='published';
INSERT INTO parcel.schema_migrations(version) VALUES(1);
