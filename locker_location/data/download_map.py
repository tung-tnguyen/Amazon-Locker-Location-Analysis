"""Download the public Michigan PBF with a bounded three-connection transfer.

Reuse a complete cached snapshot after checking its SHA-256. Responses must refer
to the same file version. The source is a map snapshot, not locker utilization.
"""

import concurrent.futures
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.request


from locker_location.config import ROOT
RAW = ROOT / 'data/raw/external'
URL = "https://data.bbbike.org/osm/pbf/region/north-america/us/michigan.osm.pbf"


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024*1024):
            sha.update(chunk)
    return sha.hexdigest()


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    target, meta = RAW / "michigan.osm.pbf", RAW / "michigan_download.json"
    if target.exists() and meta.exists():
        metadata = json.loads(meta.read_text())
        if target.stat().st_size != metadata["bytes"] or digest(target) != metadata["sha256"]:
            raise ValueError("Cached map fails integrity check")
        print("Reused verified map snapshot", metadata["bytes"], "bytes")
        return
    started = time.monotonic()
    request = urllib.request.Request(URL, headers={"Range": "bytes=0-0"})
    with urllib.request.urlopen(request, timeout=40) as response:
        match = re.fullmatch(r"bytes 0-0/(\d+)", response.headers.get("Content-Range", ""))
        if response.status != 206 or not match:
            raise ValueError("Server did not provide a bounded range response")
        total = int(match.group(1))
        version = (response.headers.get("Last-Modified"), response.headers.get("ETag"))
        response.read()

    def download_part(index):
        start, end = total*index//3, total*(index+1)//3-1
        path = RAW / f"michigan_bbbike_{index}.part"
        request = urllib.request.Request(URL, headers={"Range": f"bytes={start}-{end}"})
        with urllib.request.urlopen(request, timeout=40) as response:
            if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{total}":
                raise ValueError("Unexpected range response")
            if (response.headers.get("Last-Modified"), response.headers.get("ETag")) != version:
                raise ValueError("Source changed during download")
            with path.open("wb") as stream:
                while chunk := response.read(1024*1024):
                    stream.write(chunk)
        if path.stat().st_size != end-start+1:
            raise ValueError("Truncated range response")
        return path

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        parts = list(pool.map(download_part, range(3)))
    assembled = RAW / "michigan.assembled"
    with assembled.open("wb") as stream:
        for part in parts:
            with part.open("rb") as source:
                while chunk := source.read(1024*1024):
                    stream.write(chunk)
    if assembled.stat().st_size != total:
        raise ValueError("Assembled size mismatch")
    checksum = digest(assembled)
    assembled.replace(target)
    meta.write_text(json.dumps({"url": URL, "bytes": total, "sha256": checksum,
                               "last_modified": version[0], "etag": version[1],
                               "seconds": round(time.monotonic()-started, 1),
                               "provider": "BBBike; OpenStreetMap data",
                               "provider_page": "https://data.bbbike.org/osm/region/north-america/us/michigan/"}, indent=2))
    for part in parts:
        part.unlink()
    print("Downloaded and verified", total, "bytes")


if __name__ == "__main__":
    main()
