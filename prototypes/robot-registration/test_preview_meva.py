import unittest
import tempfile
from pathlib import Path
from copy import deepcopy
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import preview_meva as editor
from server.robot_model_import import hashes
from server.robot_registry import resolve_variant
from server.retarget.robot_model_info import robot_model_metadata, robot_model_metadata_from_runtime
from server.retarget.robot_runtime_definition import load_robot_runtime_definition


class MappingEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = editor.base_config()

    def test_save_recompute_reload_without_approval_or_model_changes(self):
        protected = [editor.PACKAGE, editor.ROOT / 'server/robots', editor.ROOT / 'G1']
        before = [hashes(p) for p in protected]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            old = editor.REVISIONS
            editor.REVISIONS = folder
            try:
                mappings = deepcopy(self.cfg['mappings'])
                mappings[0]['orientation_weight'] = .75
                one = editor.save_revision(mappings)
                two = editor.save_revision(mappings)
                self.assertNotEqual(one['revision'], two['revision'])
                self.assertFalse(one['approved'])
                self.assertEqual(editor.current_config()['mappings'], mappings)
                asset = editor.read(folder / one['revision'] / 'offsets_candidate.json')
                reference = editor.read(editor.SETUP / 'offsets_candidate.json')
                self.assertEqual(asset['offsets_wxyz_by_link'], reference['offsets_wxyz_by_link'])
                self.assertEqual(len(asset['details']), 14)
                self.assertTrue((folder / one['revision'] / 'report.json').is_file())
            finally:
                editor.REVISIONS = old
        self.assertEqual(before, [hashes(p) for p in protected])

    def test_rejects_bad_mappings_without_creating_files(self):
        invalid = [[], [self.cfg['mappings'][0]] * 2]
        for replacement in ({'target_link': '__missing__'}, {'orientation_weight': -1},
                            {'orientation_weight': float('nan')}, {'source_segment': '__missing__'}):
            mappings = deepcopy(self.cfg['mappings']); mappings[0].update(replacement); invalid.append(mappings)
        with tempfile.TemporaryDirectory() as tmp:
            for mappings in invalid:
                with self.subTest(mappings=mappings), self.assertRaises((ValueError, KeyError)):
                    editor.save_revision(mappings, Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_existing_metadata_entrypoint_unchanged(self):
        for variant in ('g1_29dof', 'k1_22dof'):
            record = resolve_variant(variant, root=editor.ROOT)
            cfg = {'robot': record.runtime_robot(editor.ROOT)}
            rt = load_robot_runtime_definition(editor.ROOT, cfg['robot'])
            self.assertEqual(robot_model_metadata(editor.ROOT, cfg), robot_model_metadata_from_runtime(rt, cfg))


if __name__ == '__main__':
    unittest.main()
