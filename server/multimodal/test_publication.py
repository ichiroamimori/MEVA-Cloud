import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
from .publication import publish
from .storage import atomic_json,read

class PublicationTests(unittest.TestCase):
    def test_metadata_failure_restores_previous_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cap=root/'2607010001';stage=root/'job'
            (cap/'capsule').mkdir(parents=True);(stage/'output/capsule').mkdir(parents=True)
            atomic_json(cap/'metadata.json',{'title':'retained'});atomic_json(cap/'capsule/capsule.json',{'version':1})
            (cap/'capsule/sync.csv').write_text('old');(stage/'output/capsule/sync.csv').write_text('new')
            def fail_manifest(path,value):
                if Path(path)==cap/'capsule/capsule.json' and value.get('version')==2:raise OSError('injected failure')
                atomic_json(path,value)
            with patch('server.multimodal.publication.atomic_json',side_effect=fail_manifest):
                with self.assertRaises(OSError):publish(cap,stage,{'version':2})
            self.assertEqual((cap/'capsule/sync.csv').read_text(),'old')
            self.assertEqual(read(cap/'capsule/capsule.json'),{'version':1})
            self.assertEqual(read(cap/'metadata.json'),{'title':'retained'})
    def test_source_tree_cannot_be_a_publish_target(self):
        with tempfile.TemporaryDirectory() as folder:
            cap=Path(folder)/'2607010001';stage=Path(folder)/'job';cap.mkdir();(stage/'output/sources').mkdir(parents=True)
            atomic_json(cap/'metadata.json',{'title':'retained'});(stage/'output/sources/original.csv').write_text('bad')
            with self.assertRaises(ValueError):publish(cap,stage,{})
            self.assertFalse((cap/'sources/original.csv').exists())
