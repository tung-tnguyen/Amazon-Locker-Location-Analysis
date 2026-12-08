"""Check distributed-data integrity and timestamp restoration after a clone."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from locker_location.config import ROOT

spec = importlib.util.spec_from_file_location('verify_study_data', ROOT / 'scripts/verify_data.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class DataDistributionTests(unittest.TestCase):
    def fixture(self, root):
        path = root / 'data/raw/lockers/grid_0_0.json'
        path.parent.mkdir(parents=True)
        payload = b'{"locationList": []}'
        path.write_bytes(payload)
        expected_time = 1_700_000_000_123_456_789
        os.utime(path, ns=(expected_time + 10_000, expected_time + 10_000))
        entry = {'path': path.relative_to(root).as_posix(), 'bytes': len(payload),
                 'sha256': hashlib.sha256(payload).hexdigest(), 'mtime_ns': expected_time}
        return path, entry

    def invoke(self, root, entries, restore=False):
        (root / 'data/manifest.json').write_text(json.dumps({'files': entries}))
        args = ['verify_data.py', *(['--restore-timestamps'] if restore else [])]
        output = io.StringIO()
        with patch.object(verifier, 'ROOT', root), patch('sys.argv', args), contextlib.redirect_stdout(output):
            result = verifier.main()
        return result, output.getvalue()

    def test_active_export_is_included_in_distribution(self):
        pointer = json.loads((ROOT / 'data/processed/analysis/current_export.json').read_text())
        manifest = json.loads((ROOT / 'data/manifest.json').read_text())
        distributed = {entry['path'] for entry in manifest['files']}
        exported = {p.relative_to(ROOT).as_posix() for p in (ROOT / pointer['path']).rglob('*') if p.is_file()}
        self.assertTrue(exported)
        self.assertTrue(exported <= distributed)
        if (ROOT / '.git').exists():
            result = subprocess.run(['git', 'check-ignore', '--stdin'], cwd=ROOT,
                                    input='\n'.join(sorted(exported)) + '\n',
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_clone_timestamps_are_reported_and_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path, entry = self.fixture(root)
            self.assertEqual(self.invoke(root, [entry])[0], 1)
            self.assertEqual(self.invoke(root, [entry], restore=True)[0], 0)
            self.assertEqual(path.stat().st_mtime_ns, entry['mtime_ns'])
            self.assertEqual(self.invoke(root, [entry])[0], 0)

    def test_corruption_blocks_all_timestamp_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path, entry = self.fixture(root)
            corrupt = root / 'data/raw/lockers/verify_0_0.json'
            corrupt.write_bytes(b'changed')
            other = {**entry, 'path': corrupt.relative_to(root).as_posix()}
            before = path.stat().st_mtime_ns
            result, output = self.invoke(root, [entry, other], restore=True)
            self.assertEqual(result, 1)
            self.assertIn('Changed:', output)
            self.assertEqual(path.stat().st_mtime_ns, before)

    def test_missing_data_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path, entry = self.fixture(root)
            path.unlink()
            result, output = self.invoke(root, [entry], restore=True)
            self.assertEqual(result, 1)
            self.assertIn('Missing:', output)

    def test_paths_outside_project_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, entry = self.fixture(root)
            result, output = self.invoke(root, [{**entry, 'path': '../outside.json'}], restore=True)
            self.assertEqual(result, 1)
            self.assertIn('Invalid manifest path:', output)


if __name__ == '__main__':
    unittest.main()
