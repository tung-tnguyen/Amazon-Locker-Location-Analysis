"""Extract streets, barrier nodes, locker tags, and possible hosts from Michigan PBF.

Scope: Detroit plus an approximately 1.5 km buffer for boundary context. POIs are
map records, not available/approved host sites. Node and way POIs can duplicate
one physical establishment. Multipolygon relation-only businesses are omitted.
"""

import collections
import json
import math
from pathlib import Path
import time

import osmium
from shapely.affinity import scale
from shapely.geometry import Point, LineString, Polygon, shape, mapping


from locker_location.config import ROOT
OUT = ROOT / 'data/interim/study'
HOST_AMENITIES = {"fuel", "library", "community_centre", "post_office"}
KEEP_TAGS = {"name", "brand", "operator", "shop", "amenity", "opening_hours", "access", "foot",
             "area", "locked", "access:conditional", "foot:conditional",
             "highway", "sidewalk", "sidewalk:left", "sidewalk:right", "oneway:foot", "oneway",
             "service", "barrier", "bridge", "tunnel", "layer", "surface", "lit", "wheelchair",
             "indoor", "entrance", "addr:housenumber", "addr:street", "addr:postcode"}


def main():
    reader = osmium.io.Reader(str(ROOT/'data/raw/external/michigan.osm.pbf'))
    header = reader.header()
    source_timestamp = header.get("osmosis_replication_timestamp")
    reader.close()
    city = shape(json.loads((OUT / "detroit_boundary.geojson").read_text())["features"][0]["geometry"])
    sx = 111320 * math.cos(math.radians(42.36))
    sy = 111320
    context = scale(scale(city, sx, sy, origin=(0, 0)).buffer(1500), 1/sx, 1/sy, origin=(0, 0))
    west, south, east, north = context.bounds
    (OUT / "map_context_boundary.geojson").write_text(json.dumps(mapping(context)))
    streams = {name: (OUT / (name + ".geojsonl")).open("w")
               for name in ("streets", "host_pois", "osm_lockers", "barriers")}
    counts = collections.Counter()
    highway_types = collections.Counter()
    host_types = collections.Counter()
    started = time.monotonic()

    def emit(category, osm_type, osm_id, geom, tags, **extra):
        point = geom.representative_point() if geom.geom_type != "Point" else geom
        feature = {"type": "Feature", "geometry": mapping(geom), "properties": {
            "osm_type": osm_type, "osm_id": str(osm_id), "within_detroit_city": city.covers(point),
            "intersects_detroit_city": geom.intersects(city), "tags": tags, **extra}}
        streams[category].write(json.dumps(feature, separators=(",", ":")) + "\n")
        counts[category] += 1

    processor = (osmium.FileProcessor(ROOT/'data/raw/external/michigan.osm.pbf')
                 .with_locations()
                 .with_filter(osmium.filter.KeyFilter("highway", "shop", "amenity", "barrier")))
    try:
        for obj in processor:
            if not (obj.is_node() or obj.is_way()):
                continue
            tags = {t.k: t.v for t in obj.tags if t.k in KEEP_TAGS}
            if obj.is_node():
                lon, lat = obj.location.lon, obj.location.lat
                if not (west <= lon <= east and south <= lat <= north):
                    continue
                geom = Point(lon, lat)
                osm_type = "node"
            else:
                coordinates = [(n.lon, n.lat) for n in obj.nodes]
                if len(coordinates) < 2:
                    continue
                # Cheap bounding-box test before allocating a geometry for a state-wide way.
                xs, ys = zip(*coordinates)
                if max(xs) < west or min(xs) > east or max(ys) < south or min(ys) > north:
                    continue
                geom = LineString(coordinates)
                osm_type = "way"
                if not geom.is_valid:
                    counts["invalid_way_geometries_skipped"] += 1
                    continue
            if not geom.intersects(context):
                continue
            if osm_type == "way" and "highway" in tags:
                # Preserve full OSM ways and their node IDs to keep network topology.
                # Their complete geometry may extend beyond the context boundary.
                emit("streets", osm_type, obj.id, geom, tags,
                     node_ids=[str(n.ref) for n in obj.nodes])
                highway_types[tags["highway"]] += 1
            if osm_type == "node" and "barrier" in tags:
                emit("barriers", osm_type, obj.id, geom, tags)
            if tags.get("amenity") == "parcel_locker":
                emit("osm_lockers", osm_type, obj.id, geom.representative_point(), tags)
            if ((tags.get("shop") and tags["shop"] not in {"vacant", "no"})
                    or tags.get("amenity") in HOST_AMENITIES):
                # A representative point in a closed way is a location approximation,
                # not an identified customer entrance or an available locker pad.
                if osm_type == "way" and coordinates[0] == coordinates[-1] and len(coordinates) >= 4:
                    polygon = Polygon(coordinates)
                    if polygon.is_valid:
                        geom = polygon
                point = geom.representative_point()
                if context.covers(point):
                    emit("host_pois", osm_type, obj.id, point, tags,
                         host_approval=None, available_space=None)
                    host_types[tags.get("shop") or tags.get("amenity")] += 1
    finally:
        for stream in streams.values():
            stream.close()
    summary = {"scope": "Detroit city plus approximate 1500 m buffer",
               "osm_replication_timestamp": source_timestamp,
               "rows": dict(counts), "highway_types": dict(highway_types), "host_types": dict(host_types),
               "processing_seconds": round(time.monotonic()-started, 1),
               "limitations": ["OSM completeness varies", "POIs may duplicate the same business across node/way records",
                               "Relation-only businesses omitted", "Host suitability and pedestrian access unverified",
                               "Full intersecting street ways retained; geometry can extend beyond buffer"]}
    (OUT / "map_extract_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
