"""Verify distributed study files and restore locker collection timestamps."""
import argparse
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restore-timestamps', action='store_true',
                        help='Restore source timestamps after cloning or copying the data')
    args = parser.parse_args()
    manifest = json.loads((ROOT / 'data/manifest.json').read_text())
    errors, timestamps = [], []
    for entry in manifest['files']:
        path = (ROOT / entry['path']).resolve()
        if not path.is_relative_to(ROOT):
            errors.append('Invalid manifest path: ' + entry['path'])
            continue
        if not path.is_file():
            errors.append('Missing: ' + entry['path'])
            continue
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if path.stat().st_size != entry['bytes'] or digest != entry['sha256']:
            errors.append('Changed: ' + entry['path'])
        if 'mtime_ns' in entry and path.stat().st_mtime_ns != entry['mtime_ns']:
            timestamps.append((path, entry['mtime_ns']))
    if errors:
        print('\n'.join(errors))
        return 1
    if args.restore_timestamps:
        for path, mtime in timestamps:
            os.utime(path, ns=(path.stat().st_atime_ns, mtime))
        print(f"Verified {len(manifest['files'])} files; restored {len(timestamps)} source timestamps.")
    elif timestamps:
        print(f"Verified {len(manifest['files'])} files; {len(timestamps)} source timestamps need restoration.")
        print('Run python scripts/verify_data.py --restore-timestamps before ingestion.')
        return 1
    else:
        print(f"Verified {len(manifest['files'])} files and source timestamps.")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
