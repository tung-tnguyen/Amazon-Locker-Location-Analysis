"""Profile collected parcel-placement inputs; no demand or revenue forecast."""

import collections
import json
from pathlib import Path
import statistics


from locker_location.config import ROOT
OUT = ROOT / 'data/interim/study'


def load(name):
    return json.loads((OUT / name).read_text())


def ratio(a, b):
    return round(100*a/b, 2) if a is not None and b is not None and b > 0 else None


def distribution(values):
    values = sorted(x for x in values if x is not None)
    return {"valid": len(values), "min": min(values), "median": statistics.median(values), "max": max(values)}


def main():
    city = next(iter(load("city_demographics.json")["data"].values()))
    def e(table, column):
        return city[table]["estimate"][column]
    population = e("B01003", "B01003001")
    households = e("B11001", "B11001001")
    housing = e("B25001", "B25001001")
    vacant = e("B25002", "B25002003")
    renters = e("B25003", "B25003003")
    multi = sum(e("B25024", "B25024" + f"{i:03d}") for i in range(4, 10))
    no_vehicle = e("B08201", "B08201002")
    assert e("B25002", "B25002002") + vacant == housing
    assert e("B25003", "B25003002") + renters == e("B25003", "B25003001")
    neighborhoods = []
    counts = collections.Counter()
    estimates = collections.Counter()
    for row in load("blockgroup_demographics.json"):
        tables = row["tables"]
        def value(table, column):
            return tables[table]["estimate"][column]
        bg_multi_values = [value("B25024", "B25024" + f"{i:03d}") for i in range(4, 10)]
        n = {"geoid": row["geoid"], "whole_blockgroup_within_city": row["whole_blockgroup_within_city"],
             "population": value("B01003", "B01003001"), "households": value("B11001", "B11001001"),
             "households_margin_of_error": tables["B11001"]["error"]["B11001001"],
             "housing_units": value("B25001", "B25001001"), "vacant_units": value("B25002", "B25002003"),
             "renter_households": value("B25003", "B25003003"),
             "housing_units_in_buildings_with_2plus_units": sum(bg_multi_values) if None not in bg_multi_values else None}
        n.update({"vacancy_pct": ratio(n["vacant_units"], n["housing_units"]),
                  "renter_household_pct": ratio(n["renter_households"], value("B25003", "B25003001")),
                  "multiunit_housing_pct": ratio(n["housing_units_in_buildings_with_2plus_units"], n["housing_units"])})
        if n["households"] == 0:
            counts["zero_household_blockgroups"] += 1
        if n["households"] and n["households_margin_of_error"] / n["households"] >= .5:
            counts["household_moe_at_least_half_estimate"] += 1
        for table in tables.values():
            for val in table["estimate"].values():
                estimates["total_cells"] += 1
                if val is None: estimates["null_cells"] += 1
                elif val < 0: estimates["negative_cells"] += 1
        neighborhoods.append(n)
    ids = [n["geoid"] for n in neighborhoods]
    assert len(ids) == len(set(ids))
    lockers = load("lockers.json")
    city_lockers = [r for r in lockers if r["within_detroit_city"]]
    assert len({r["id"] for r in lockers}) == len(lockers)
    point_rows = load("detroit_blocks2020.json")
    report = {
        "scope": "Detroit city; suburban locker and map-buffer context retained separately",
        "time_reference": {"operator_locator": "2026-12-05 local collection; one snapshot, not history",
                           "acs": "2020–2024 five-year estimates", "boundaries": "2024",
                           "block_counts": "2020 Census; point-based city membership"},
        "city_acs": {"population": population, "households": households, "housing_units": housing,
                     "vacant_units": vacant, "vacancy_pct": ratio(vacant, housing),
                     "renter_households": renters, "renter_household_pct": ratio(renters, households),
                     "no_vehicle_households_city_only": no_vehicle,
                     "no_vehicle_household_pct_city_only": ratio(no_vehicle, households),
                     "housing_units_in_buildings_with_2plus_units": multi,
                     "multiunit_housing_pct": ratio(multi, housing)},
        "dataset_sizes": {"blockgroups": len(neighborhoods),
                          "blockgroups_wholly_inside_city": sum(n["whole_blockgroup_within_city"] for n in neighborhoods),
                          "blockgroups_crossing_city_border": sum(not n["whole_blockgroup_within_city"] for n in neighborhoods),
                          "demographic_tables_per_blockgroup": 6,
                          "demographic_estimate_cells": estimates["total_cells"],
                          "census2020_block_points_in_city": len(point_rows),
                          "amazon_lockers_in_city": len(city_lockers),
                          "amazon_lockers_including_suburban_context": len(lockers)},
        "inventory_quality": {"source_flag_true_in_city": sum(r["source_isRestricted"] is True for r in city_lockers),
                              "source_flag_false_in_city": sum(r["source_isRestricted"] is False for r in city_lockers),
                              "independently_verified_public_access_count": 0,
                              "city_lockers_with_one_blockgroup_match": sum(len(r["blockgroup_matches"]) == 1 for r in city_lockers)},
        "demographic_quality": {**dict(counts), **dict(estimates),
                                "null_cells": estimates["null_cells"], "negative_cells": estimates["negative_cells"]},
        "neighborhood_distributions": {key: distribution(n[key] for n in neighborhoods)
                                       for key in ("population", "households", "housing_units", "vacancy_pct", "renter_household_pct")},
        "financial": {"site_revenue_records": 0, "site_parcel_volume_records": 0,
                      "cost_context_sources": len(json.loads((ROOT / "configs" / "parcel_financial_evidence.json").read_text())["sources"])},
        "limitations": ["Residential characteristics are not measured parcel demand",
                        "Single-operator locker sample; access and inventory completeness unresolved",
                        "Current lockers combined with older demographic estimates and 2020 block counts",
                        "Border-crossing blockgroups must not be counted entirely as city residents",
                        "City totals use the published city estimates, not a sum of partial blockgroups",
                        "2020 housing units include vacant units and are not occupied households",
                        "No parcel usage, capacity, current site cost, or revenue records obtained"],
    }
    audit = ROOT / 'data/raw/lockers' / "inventory_audit.json"
    if audit.exists():
        report["inventory_quality"]["directory_comparison"] = json.loads(audit.read_text())
    if (OUT / "inventory_city_audit.json").exists():
        report["inventory_quality"]["city_directory_scope_check"] = load("inventory_city_audit.json")
    if (OUT / "map_extract_summary.json").exists():
        report["time_reference"]["map_replication_timestamp"] = load("map_extract_summary.json")["osm_replication_timestamp"]
    for name in ("streets", "host_pois", "osm_lockers", "barriers"):
        path = OUT / (name + ".geojsonl")
        if not path.exists():
            report["dataset_sizes"][name] = "pending extraction"
            continue
        map_rows = [json.loads(line) for line in path.open()]
        report["dataset_sizes"][name + "_with_buffer"] = len(map_rows)
        report["dataset_sizes"][name + "_city"] = sum(r["properties"]["within_detroit_city"] for r in map_rows)
        if name == "host_pois":
            report["host_poi_types_city"] = dict(collections.Counter(
                r["properties"]["tags"].get("shop") or r["properties"]["tags"].get("amenity")
                for r in map_rows if r["properties"]["within_detroit_city"]))
            report["host_quality"] = {
                "missing_hours_pct": ratio(sum(not r["properties"]["tags"].get("opening_hours") for r in map_rows), len(map_rows)),
                "missing_name_pct": ratio(sum(not r["properties"]["tags"].get("name") for r in map_rows), len(map_rows)),
                "approved_host_sites": 0,
                "physical_business_deduplication_complete": False}
        if name == "streets":
            report["street_quality"] = {
                "distinct_network_node_ids": len({node for r in map_rows for node in r["properties"]["node_ids"]}),
                "road_path_types": dict(collections.Counter(r["properties"]["tags"]["highway"] for r in map_rows)),
                "walking_eligibility_filter_applied": False,
                "sidewalk_tags_unrecorded_pct": ratio(sum(not any(
                    key in r["properties"]["tags"] for key in ("sidewalk", "sidewalk:left", "sidewalk:right"))
                    for r in map_rows), len(map_rows))}
    (OUT / "neighborhoods.json").write_text(json.dumps(neighborhoods, indent=2))
    (OUT / "dataset_overview.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
