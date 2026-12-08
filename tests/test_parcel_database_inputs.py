"""Guard database-weight consumption and immutable analysis exports."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shapely.geometry import box,mapping

from locker_location.analysis.baseline import allocate_households
from locker_location import pipeline as workflow


class DatabaseWeights(unittest.TestCase):
    def allocate(self,weights):
        blocks=[{'geoid':'a','longitude':.2,'latitude':.5,'housing_units_2020':10},
                {'geoid':'b','longitude':.8,'latitude':.5,'housing_units_2020':30}]
        neighborhoods=[{'geoid':'group','households':100,'whole_blockgroup_within_city':True}]
        features=[{'properties':{'GEOID':'group'},'geometry':mapping(box(0,0,1,1))}]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'weights.json';path.write_text(json.dumps(weights))
            return allocate_households(blocks,neighborhoods,features,path)[0]

    def test_valid_database_values_are_used(self):
        weights=self.allocate({'a':25.00000001,'b':75})
        self.assertEqual(weights[0],25.00000001)

    def test_invalid_or_incomplete_weights_are_rejected(self):
        for weights in [{'a':-1,'b':101},{'a':30,'b':70},{'a':25}]:
            with self.subTest(weights=weights),self.assertRaises(ValueError):self.allocate(weights)


class ExportIntegrity(unittest.TestCase):
    def test_verified_export_and_tamper_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp);folder=out/'inputs'/'bundle';folder.mkdir(parents=True)
            payload=folder/'weights.json';payload.write_text('{"a":25}')
            manifest={'files':{'weights.json':hashlib.sha256(payload.read_bytes()).hexdigest()}}
            identity=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            (folder/'export_manifest.json').write_text(json.dumps({**manifest,'export_id':identity}))
            (out/'current_export.json').write_text(json.dumps({'path':str(folder),'export_id':identity}))
            with patch.object(workflow,'OUT',out):
                self.assertEqual(workflow.bundle(),folder.resolve())
                payload.write_text('{"a":999}')
                with self.assertRaisesRegex(ValueError,'Analysis input changed'):workflow.bundle()

    def test_pointer_outside_archive_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp)
            (out/'current_export.json').write_text(json.dumps({'path':str(out/'other'),'export_id':'x'}))
            with patch.object(workflow,'OUT',out),self.assertRaisesRegex(ValueError,'outside input archive'):
                workflow.bundle()


if __name__=='__main__':unittest.main()
