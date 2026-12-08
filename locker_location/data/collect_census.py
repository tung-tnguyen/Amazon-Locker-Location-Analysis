"""Collect Detroit Census boundaries and ACS household estimates.

ACS 2024 matches the geographic vintage. Census Reporter republishes ACS data.
Raw responses and source profiles are saved locally.
"""

import concurrent.futures
import datetime
import hashlib
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request

from shapely.geometry import Point, shape, mapping


from locker_location.config import ROOT
OUT = ROOT / 'data/interim/study'
RAW = ROOT/'data/raw/external'
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/"
TABLES = "B01003,B11001,B25001,B25002,B25003,B25024"


def url(base, **params):
    return base + "?" + urllib.parse.urlencode(params)


def fetch(name, source_url):
    path = RAW / (name + ".json")
    if path.exists():
        data = json.loads(path.read_text())
    else:
        for attempt in range(3):
            try:
                request = urllib.request.Request(source_url, headers={"User-Agent": "ParcelResearch/0.2"})
                with urllib.request.urlopen(request, timeout=50) as response:
                    body = response.read()
                data = json.loads(body)
                if data.get("error") or data.get("exceededTransferLimit"):
                    raise ValueError(f"Source error/truncation: {name}")
                path.write_bytes(body)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
    if data.get("error") or data.get("exceededTransferLimit"):
        raise ValueError(f"Cached source error/truncation: {name}")
    return data


def save(name, data):
    (OUT / name).write_text(json.dumps(data, indent=2))


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    boundary_url = url(TIGER + "TIGERweb/tigerWMS_ACS2024/MapServer/28/query",
                       where="GEOID='2622000'", outFields="GEOID,NAME,AREALAND,AREAWATER",
                       returnGeometry="true", outSR=4326, f="geojson")
    boundary = fetch("detroit_boundary", boundary_url)
    assert len(boundary["features"]) == 1
    city = shape(boundary["features"][0]["geometry"])
    if not city.is_valid:
        raise ValueError("Invalid city geometry")
    sources = {"detroit_boundary": boundary_url}
    bg_url = url(TIGER + "TIGERweb/tigerWMS_ACS2024/MapServer/10/query",
                 where="STATE='26' AND COUNTY='163'", outFields="GEOID,NAME,AREALAND,AREAWATER",
                 returnGeometry="true", outSR=4326, f="geojson")
    block_url = url(TIGER + "Census2020/tigerWMS_Census2020/MapServer/10/query",
                    where="STATE='26' AND COUNTY='163'",
                    outFields="GEOID,HU100,POP100,INTPTLON,INTPTLAT", returnGeometry="false", f="json")
    city_acs_url = url("https://api.censusreporter.org/1.0/data/show/acs2024_5yr",
                       table_ids=TABLES + ",B08201", geo_ids="16000US2622000")
    sources.update({"wayne_blockgroups": bg_url, "wayne_blocks2020": block_url, "city_acs": city_acs_url})
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {name: pool.submit(fetch, name, sources[name])
                 for name in ("wayne_blockgroups", "wayne_blocks2020", "city_acs")}
        bg_data, blocks, city_acs = [tasks[name].result() for name in tasks]
    groups = []
    for feature in bg_data["features"]:
        geom = shape(feature["geometry"])
        overlap = geom.intersection(city)
        if overlap.area > 1e-10:
            feature["properties"]["whole_blockgroup_within_city"] = city.covers(geom)
            feature["properties"]["city_overlap_fraction_of_geometry"] = overlap.area / geom.area
            groups.append(feature)
    ids = ["15000US" + f["properties"]["GEOID"] for f in groups]
    # B08201 is not available at this geography in the selected release. Keep
    # only the six verified block-group tables; no missing values are imputed.
    sources["acs_wayne_blockgroups"] = url(
        "https://api.censusreporter.org/1.0/data/show/acs2024_5yr",
        table_ids=TABLES, geo_ids="150|05000US26163")
    result = fetch("acs_wayne_blockgroups", sources["acs_wayne_blockgroups"])
    acs = {k: v for k, v in result["data"].items() if k in set(ids)}
    tables = result["tables"]
    if set(acs) != set(ids):
        raise ValueError("ACS block-group IDs do not reconcile")
    if any(set(row) != set(TABLES.split(",")) for row in acs.values()):
        raise ValueError("Missing demographic table")
    bg_rows = []
    for feature in groups:
        p = feature["properties"]
        geoid = "15000US" + p["GEOID"]
        row = {"geoid": p["GEOID"], "whole_blockgroup_within_city": p["whole_blockgroup_within_city"],
               "city_overlap_fraction_of_geometry": p["city_overlap_fraction_of_geometry"], "tables": acs[geoid]}
        bg_rows.append(row)
    block_rows = []
    for feature in blocks["features"]:
        p = feature["attributes"]
        point = Point(float(p["INTPTLON"]), float(p["INTPTLAT"]))
        # Interior-point membership is explicit; it is not an exact block/city overlay.
        if city.covers(point):
            block_rows.append({"geoid": p["GEOID"], "population_2020": p["POP100"],
                               "housing_units_2020": p["HU100"], "longitude": point.x, "latitude": point.y})
    records = {}
    pilot = ROOT / 'data/raw/lockers'
    for pattern in ("grid_*.json", "offset_*.json", "verify_*.json"):
        for path in sorted(pilot.glob(pattern)):
            for record in json.loads(path.read_text())["locationList"]:
                records[record["id"]] = record
    lockers = []
    for record in records.values():
        if record.get("accessPointType") != "LOCKER":
            continue
        loc = record["location"]
        point = Point(loc["longitude"], loc["latitude"])
        matches = [f["properties"]["GEOID"] for f in groups if shape(f["geometry"]).covers(point)]
        lockers.append({"id": record["id"], "name": record["name"], "longitude": point.x,
                        "latitude": point.y, "within_detroit_city": city.covers(point),
                        "source_isRestricted": record.get("isRestricted"), "verified_public_access": None,
                        "blockgroup_matches": matches, "city_label": record.get("city"),
                        "postal_code": record.get("postalCode"),
                        "address": [record.get(k) for k in ("addressLine1", "addressLine2", "addressLine3")],
                        "hours": record.get("operationalInfo"), "directions": record.get("friendlyDirections")})
    save("detroit_boundary.geojson", boundary)
    save("detroit_blockgroups.geojson", {"type": "FeatureCollection", "features": groups})
    save("blockgroup_demographics.json", bg_rows)
    save("demographic_table_dictionary.json", tables)
    save("city_demographics.json", city_acs)
    save("detroit_blocks2020.json", block_rows)
    save("lockers.json", lockers)
    manifest = []
    for name, source_url in sources.items():
        p = RAW / (name + ".json")
        manifest.append({"file": str(p.relative_to(ROOT)), "url": source_url,
                         "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size,
                         "local_mtime_utc": datetime.datetime.fromtimestamp(p.stat().st_mtime, datetime.timezone.utc).isoformat()})
    save("source_manifest.json", manifest)
    print(json.dumps({"status": "collected", "city": boundary["features"][0]["properties"],
                      "blockgroups_intersecting_city": len(groups), "city_block_points_2020": len(block_rows),
                      "lockers_city": sum(r["within_detroit_city"] for r in lockers),
                      "lockers_with_suburban_context": len(lockers), "demographic_tables": TABLES.split(",")}))


if __name__ == "__main__":
    main()
