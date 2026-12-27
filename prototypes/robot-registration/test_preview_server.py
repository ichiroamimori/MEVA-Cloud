import unittest
from pathlib import Path
from fastapi import HTTPException
from preview_server import info, config, asset, PACKAGE, ROOT
from server.robot_model_import import hashes


class PreviewTests(unittest.TestCase):
    def test_read_only_manifest_viewer(self):
        protected = [PACKAGE, ROOT / 'server/robots', ROOT / 'G1']
        before = [hashes(p) for p in protected]
        metadata = info()
        query = {k: metadata[k] for k in ('manufacturer', 'robot_id', 'robot_variant')}
        result = config(**query)
        self.assertEqual(result['model_path'], 'g1_29dof.xml')
        self.assertEqual(len(result['files']), 37)
        for entry in result['files']:
            received = asset(**query, path=entry['path'])
            self.assertEqual(Path(received.path).read_bytes(),
                             (PACKAGE / 'runtime' / entry['path']).read_bytes())
        for path in ('../manifest.json', 'manifest.json', '../../server/robots/robots.json'):
            with self.assertRaises(HTTPException) as error:
                asset(**query, path=path)
            self.assertEqual(error.exception.status_code, 404)
        with self.assertRaises(HTTPException) as error:
            config(**{**query, 'robot_variant': 'g1_29dof'})
        self.assertEqual(error.exception.status_code, 404)
        self.assertEqual(before, [hashes(p) for p in protected])


if __name__ == '__main__':
    unittest.main()
