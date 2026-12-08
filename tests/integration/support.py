"""Helpers for isolated PostgreSQL/PostGIS integration tests."""
from pathlib import Path
import os
import subprocess
from locker_location.database.server import BIN as PROJECT_BIN
BIN = Path(os.environ.get('PG_BIN', PROJECT_BIN))

def run(*args):
    result = subprocess.run([str(x) for x in args], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(result.stdout)
    return result.stdout
