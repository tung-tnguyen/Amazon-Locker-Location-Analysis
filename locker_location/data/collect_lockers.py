"""Collect overlapping Detroit-area public locker locator responses.

Run with Python's standard library. Outputs are research samples, not a complete
inventory, a routing analysis, or evidence of parcel demand. Amazon's public
locator endpoint is undocumented and may change. No login or private API is used.
"""

from locker_location.config import ROOT
import concurrent.futures
import datetime
import json
from pathlib import Path
import urllib.parse
import urllib.request


OUTPUT = ROOT / 'data/raw/lockers'
BASE = "https://www.amazon.com/location_selector/fetch_locations"
BBOX = (42.25, -83.30, 42.50, -82.90)


def fetch(name, url):
    path = OUTPUT / (name + ".json")
    if path.exists():
        return json.loads(path.read_text())
    request = urllib.request.Request(url, headers={"User-Agent": "ParcelFeasibilityResearch/0.1"})
    with urllib.request.urlopen(request, timeout=40) as response:
        payload = json.load(response)
    path.write_text(json.dumps(payload))
    return payload


def query(name, lat, lon):
    url = BASE + "?" + urllib.parse.urlencode({
        "latitude": lat, "longitude": lon,
        "clientId": "amazon_us_add_to_addressbook_mkt_mobile",
        "countryCode": "US", "sortType": "DISTANCE",
    })
    try:
        result = fetch(name, url)
        if result.get("isErrored", True):
            raise ValueError("Locator reported an error")
        return {"name": name, "latitude": lat, "longitude": lon,
                "records": result["locationList"]}
    except Exception as error:
        return {"name": name, "error": str(error), "records": []}


def is_unflagged_locker(record):
    # This is a source flag, not verified public access. Flagged records are
    # retained because the source does not explain the restriction consistently.
    return record.get("accessPointType") == "LOCKER" and record.get("isRestricted") is False


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    # An initial grid plus an offset grid checks for additional results caused by
    # the locator's apparent nearest-20 truncation. It does not prove completeness.
    first = [(f"grid_{i}_{j}", 42.28 + .065*i, -83.26 + .105*j)
             for i in range(4) for j in range(4)]
    second = [(f"offset_{i}_{j}", 42.3125 + .065*i, -83.2075 + .105*j)
              for i in range(3) for j in range(3)]
    verification = [(f"verify_{i}_{j}", 42.29625 + .065*i, -83.23375 + .105*j)
                    for i in range(4) for j in range(4)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda args: query(*args), first + second + verification))
    first_ids = {r["id"] for x in results[:len(first)] for r in x["records"]}
    second_ids = {r["id"] for x in results[:len(first)+len(second)] for r in x["records"]}
    records = {r["id"]: r for x in results for r in x["records"]}
    lockers = [r for r in records.values() if r.get("accessPointType") == "LOCKER"]
    in_box = [r for r in lockers if BBOX[0] <= r["location"]["latitude"] <= BBOX[2]
              and BBOX[1] <= r["location"]["longitude"] <= BBOX[3]]
    summary = {
        "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "scope": "Detroit-area rectangle; NOT Detroit city boundary",
        "neighborhood_counties": ["Wayne", "Oakland", "Macomb"],
        "bbox_south_west_north_east": BBOX,
        "searches": len(results), "failed_searches": [r for r in results if "error" in r],
        "response_counts": [len(r["records"]) for r in results],
        "unique_pickup_points": len(records), "initial_grid_unique_pickup_points": len(first_ids),
        "offset_grid_added_pickup_points": len(second_ids - first_ids),
        "offset_grid_added_unflagged_lockers_in_bbox": sum(
            is_unflagged_locker(r) and
            r["id"] in second_ids and r["id"] not in first_ids for r in in_box),
        "verification_grid_added_pickup_points": len(set(records) - second_ids),
        "verification_grid_added_unflagged_lockers_in_bbox": sum(
            is_unflagged_locker(r) and r["id"] not in second_ids for r in in_box),
        "verification_grid_added_all_lockers_in_bbox": sum(r["id"] not in second_ids for r in in_box),
        "unique_lockers": sum(r.get("accessPointType") == "LOCKER" for r in records.values()),
        "restriction_flag_true_lockers": sum(r.get("accessPointType") == "LOCKER" and
                                  r.get("isRestricted") is True for r in records.values()),
        "all_lockers_in_bbox": len(in_box),
        "unflagged_lockers_in_bbox": sum(is_unflagged_locker(r) for r in in_box),
        "flagged_lockers_in_bbox": sum(r.get("isRestricted") is True for r in in_box),
        "public_access_verified": False,
        "limitations": ["Completeness not independently validated", "Single operator only",
                        "Source restriction flag is not sufficient evidence of private access",
                        "No walking routes or service areas calculated"],
    }
    audit=ROOT/'reports/validation/locker_collection.json'
    audit.parent.mkdir(parents=True,exist_ok=True)
    audit.write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
