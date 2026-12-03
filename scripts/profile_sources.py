"""Read-only aggregate profile and hash verification of the imported raw snapshot."""
import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def main():
    manifest = json.loads((ROOT / "docs/source_snapshot.json").read_text())
    files = {}
    for entry in manifest["files"]:
        path = ROOT / entry["path"]
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != entry["sha256"]:
            raise SystemExit("Snapshot hash mismatch: " + entry["path"])
        if path.suffix == ".csv":
            frame = pd.read_csv(path, dtype={"recommendationid": "string", "steamid": "string"})
        else:
            frame = pd.read_json(path, lines=True)
        files[entry["path"]] = {
            "rows": len(frame),
            "apps": int(frame.appid.nunique()),
            "columns": list(frame.columns),
            "null_counts": frame.isna().sum().to_dict(),
        }
        if "recommendationid" in frame:
            text = frame.review.fillna("").str.replace(r"\s+", " ", regex=True).str.strip()
            clean = frame.loc[frame.appid.notna() & text.ne("")].drop_duplicates("recommendationid")
            files[entry["path"]].update({
                "duplicate_review_ids": int(frame.recommendationid.duplicated().sum()),
                "normalized_nonblank_reviews": len(clean),
                "normalized_review_apps": int(clean.appid.nunique()),
                "source_language_counts": frame.language.value_counts().to_dict(),
            })
    print(json.dumps({"snapshot_hashes_verified": True, "files": files}, indent=2))


if __name__ == "__main__":
    main()
