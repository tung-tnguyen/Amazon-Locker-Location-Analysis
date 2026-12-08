-- SQL CHECK permits UNKNOWN, so enforce the missing-node case explicitly.
ALTER TABLE parcel.map_features ADD CONSTRAINT map_features_street_nodes_required
 CHECK(feature_kind<>'street' OR node_ids IS NOT NULL);
ALTER TABLE parcel.geographic_areas ADD CONSTRAINT geographic_attributes_object
 CHECK(jsonb_typeof(attributes)='object');
INSERT INTO parcel.schema_migrations(version) VALUES(3);
