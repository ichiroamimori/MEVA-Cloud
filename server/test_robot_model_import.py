import json
from pathlib import Path
import tempfile
import unittest

from server.robot_model_import import compare, generate, hashes


MODEL = '''<mujoco><compiler angle="radian"/><worldbody>
<body name="base" pos="0 0 1"><freejoint name="floating"/>
<geom type="sphere" size=".1"/><body name="arm" pos="0 0 .2">
<joint name="bend" axis="0 1 0" range="-.4 .7"/>
<geom type="capsule" size=".05 .2"/></body></body></worldbody></mujoco>'''


class ModelImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'robot.xml').write_text(MODEL, encoding='utf-8')
        self.output = self.root / 'candidate'

    def generate(self, output=None):
        return generate(self.source, 'robot.xml', output or self.output,
                        manufacturer='test', robot='example', variant='candidate')

    def test_extracts_model_only_and_preserves_input(self):
        before = hashes(self.source)
        a = self.generate()
        b = self.generate(self.root / 'other')
        manifest = json.loads((self.output / 'manifest.json').read_text())
        v = manifest['variants'][0]
        self.assertEqual((v['root_body'], v['dof'], v['output_joint_order']),
                         ('base', 1, ['bend']))
        self.assertFalse(v['enabled'])
        self.assertNotIn('retargeting', v)
        self.assertNotIn('retarget_assets', v)
        self.assertEqual(before, hashes(self.source))
        self.assertEqual((self.source / 'robot.xml').read_bytes(),
                         (self.output / 'runtime/robot.xml').read_bytes())
        result = compare(a, b)
        self.assertTrue(result['pass'])
        self.assertEqual(result['poses'], 4)

    def test_existing_output_and_source_are_protected(self):
        self.output.mkdir()
        marker = self.output / 'keep.txt'
        marker.write_text('keep')
        with self.assertRaises(FileExistsError):
            self.generate()
        for output in (self.source, self.source / 'nested', self.root):
            with self.assertRaises(ValueError):
                self.generate(output)
        self.assertEqual(marker.read_text(), 'keep')

    def test_unsupported_models_fail_before_output(self):
        for model in (MODEL.replace('axis="0 1 0"', 'type="slide" axis="0 1 0"'),
                      MODEL.replace('<freejoint name="floating"/>', ''),
                      MODEL.replace('</worldbody>', '<body name="extra"/></worldbody>'),
                      MODEL.replace('<compiler angle="radian"/>', '<include file="other.xml"/>')):
            with self.subTest(model=model):
                (self.source / 'robot.xml').write_text(model)
                with self.assertRaises(ValueError):
                    self.generate()
                self.assertFalse(self.output.exists())

    def test_missing_or_external_assets_fail_before_output(self):
        for name in ('missing.stl', '../outside.stl'):
            (self.source / 'robot.xml').write_text(MODEL.replace('<worldbody>',
                f'<asset><mesh name="missing" file="{name}"/></asset><worldbody>'))
            with self.assertRaises(ValueError):
                self.generate()
            self.assertFalse(self.output.exists())

    def test_comparison_detects_changed_range(self):
        a = self.generate()
        (self.source / 'robot.xml').write_text(MODEL.replace('-.4 .7', '-.4 .8'))
        b = self.generate(self.root / 'changed')
        result = compare(a, b)
        self.assertFalse(result['pass'])
        self.assertFalse(result['structure']['jnt_range'])
        self.assertEqual(result['fk_status'], 'not_run')


if __name__ == '__main__':
    unittest.main()
