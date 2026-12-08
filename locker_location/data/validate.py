"""Validate source integrity, geographic membership, and Census accounting."""

import hashlib
import json
from pathlib import Path

from shapely.geometry import Point, shape


from locker_location.config import ROOT
OUT = ROOT / 'data/interim/study'


def load(name):
    return json.loads((OUT / name).read_text())


def main():
    city = shape(load("detroit_boundary.geojson")["features"][0]["geometry"])
    assert city.is_valid and not city.is_empty
    checks = ["City polygon valid"]
    for source in load("source_manifest.json"):
        # Frozen manifests used paths relative to their original collection folder.
        relative=Path(source['file'])
        path=(ROOT/'data/raw/external'/relative.name) if relative.parts[0]=='raw' else ROOT/relative
        body = path.read_bytes()
        assert len(body) == source["bytes"]
        assert hashlib.sha256(body).hexdigest() == source["sha256"]
    checks.append("Census source sizes and SHA-256 checksums match manifest")
    groups = {f["properties"]["GEOID"]: shape(f["geometry"])
              for f in load("detroit_blockgroups.geojson")["features"]}
    rows = load("blockgroup_demographics.json")
    assert len(rows) == len(groups) == len({r["geoid"] for r in rows})
    assert set(groups) == {r["geoid"] for r in rows}
    for row in rows:
        tables = row["tables"]
        for table in tables.values():
            assert set(table["estimate"]) == set(table["error"])
            assert all(v is not None and v >= 0 for v in table["estimate"].values())
            assert all(v is not None and v >= 0 for v in table["error"].values())
        def estimate(table, col): return tables[table]["estimate"][col]
        assert estimate("B25002", "B25002001") == sum(estimate("B25002", c) for c in ("B25002002", "B25002003"))
        assert estimate("B25003", "B25003001") == sum(estimate("B25003", c) for c in ("B25003002", "B25003003"))
        assert estimate("B11001", "B11001001") == sum(estimate("B11001", c) for c in ("B11001002", "B11001007"))
        assert estimate("B25024", "B25024001") == sum(estimate("B25024", f"B25024{i:03d}") for i in range(2,12))
    checks.append("All block-group estimates/MOEs present, nonnegative, and accounting identities reconcile")
    lockers = load("lockers.json")
    assert len(lockers) == len({r["id"] for r in lockers})
    for row in lockers:
        point = Point(row["longitude"], row["latitude"])
        assert row["within_detroit_city"] == city.covers(point)
        if row["within_detroit_city"]:
            assert len(row["blockgroup_matches"]) == 1
            assert groups[row["blockgroup_matches"][0]].covers(point)
        assert row["verified_public_access"] is None
    checks.append("Locker IDs unique; city membership and neighborhood joins valid; access uncertainty retained")
    blocks = load("detroit_blocks2020.json")
    assert len(blocks) == len({r["geoid"] for r in blocks})
    assert all(city.covers(Point(r["longitude"], r["latitude"])) for r in blocks)
    # Independent published control: Census Bureau QuickFacts, 2020 census
    # population (not the subsequent revised population-estimates base).
    assert sum(r["population_2020"] for r in blocks) == 639111
    checks.append("2020 block population reconciles to Census QuickFacts city control: 639,111")
    for category in ("streets", "host_pois", "osm_lockers", "barriers"):
        keys = set()
        path = OUT / (category + ".geojsonl")
        if not path.exists():
            raise ValueError(f"Map extraction not complete: {category}")
        for line in path.open():
            feature = json.loads(line)
            geom = shape(feature["geometry"])
            assert geom.is_valid and not geom.is_empty
            p = feature["properties"]
            key = (p["osm_type"], p["osm_id"])
            assert key not in keys
            keys.add(key)
            if category == "streets":
                assert len(p["node_ids"]) == len(feature["geometry"]["coordinates"])
            if category == "host_pois":
                assert p["host_approval"] is None and p["available_space"] is None
    checks.append("Map geometries/IDs valid; street topology retained; host eligibility not invented")
    report = {"status": "passed", "checks": checks,
              "population_control_url": "https://www.census.gov/quickfacts/fact/table/detroitcitymichigan/HSG860223",
              "not_validated": ["Inventory completeness", "Public access", "Physical business deduplication",
                                "Walking crossing/connector safety", "Host availability", "Financial forecasts"]}
    (OUT / "validation.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
