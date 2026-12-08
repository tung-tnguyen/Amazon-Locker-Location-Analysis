"""Install the pinned official PG16/PostGIS bundle only under ignored .tools/.

macOS only. No system PostgreSQL changes, services, credentials, or root writes.
The release asset SHA-256 is pinned from PostgresApp's GitHub release metadata.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request

from locker_location.config import ROOT
TOOLS=ROOT/'.tools'
URL='https://github.com/PostgresApp/PostgresApp/releases/download/v2.9.7/Postgres-2.9.7-16.dmg'
CHECKSUM='cdd4023c68cd0a21b8de6ac7c6e325097182a44e60ab037531ba5ac713274661'


def main():
    TOOLS.mkdir(exist_ok=True)
    image=TOOLS/'Postgres-2.9.7-16.dmg'
    app=TOOLS/'Postgres.app';binary=app/'Contents/Versions/16/bin'
    if not app.exists():
        if not image.exists():
            with urllib.request.urlopen(URL,timeout=45) as response,image.open('wb') as target:
                while chunk:=response.read(1024*1024):target.write(chunk)
        if hashlib.sha256(image.read_bytes()).hexdigest()!=CHECKSUM:
            raise RuntimeError('PostgresApp release digest mismatch; refusing installation')
        if not app.exists():
            with tempfile.TemporaryDirectory(prefix='parcel-pg-mount-',dir='/tmp') as tmp:
                mount=Path(tmp)/'volume';mount.mkdir()
                subprocess.run(['hdiutil','attach','-nobrowse','-readonly','-mountpoint',str(mount),str(image)],check=True)
                try:shutil.copytree(mount/'Postgres.app',app,symlinks=True)
                finally:subprocess.run(['hdiutil','detach',str(mount)],check=True)
    version=subprocess.run([str(binary/'postgres'),'--version'],check=True,capture_output=True,text=True).stdout.strip()
    if '16.16' not in version or not (app/'Contents/Versions/16/share/postgresql/extension/postgis.control').exists():
        raise RuntimeError('Unexpected PostgreSQL bundle contents')
    metadata={'source':URL,'sha256':CHECKSUM,'postgres_version':version,
              'postgis':'3.4.6; independently verified by integration tests','bin':str(binary)}
    (TOOLS/'parcel_pg_tools.json').write_text(json.dumps(metadata,indent=2))
    image.unlink(missing_ok=True)
    print(json.dumps(metadata,indent=2))


if __name__=='__main__':main()
