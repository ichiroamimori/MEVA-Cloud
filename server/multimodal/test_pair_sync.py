import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from . import pair_sync as pair
from .selected_pose_sync import SEGMENTS, validate_segments, estimate_selected
from .test_external_sync import fixture


ENTRIES=[dict(id='n',type='NEON',name='n',path='neon',imu=True,video=True),dict(id='m',type='MEVA',name='m',path='motion.csv',imu=True,video=False),dict(id='v',type='VIDEO',name='video',path='video.mp4',imu=False,video=True)]


def imu(reference='n',target='m'):
    return dict(reference=reference,target=target,method='imu',signals=['gyro'],segments=[])


class PairSyncTests(unittest.TestCase):
    def test_only_connected_devices_can_be_references(self):
        with self.assertRaises(ValueError):pair.validate_plan([imu(),dict(reference='v',target='m',method='manual')],ENTRIES)

    def test_cycle_is_rejected(self):
        with self.assertRaises(ValueError):pair.validate_plan([imu(),imu('m','n')],ENTRIES)

    def test_only_current_settings_are_required_during_execution(self):
        plan=[imu(),dict(reference='m',target='v',method='mp',segments=[])]
        pair.validate_plan(plan,ENTRIES,0)
        with self.assertRaises(ValueError):pair.validate_plan(plan,ENTRIES)

    def test_nine_segments_and_maximum_three(self):
        self.assertEqual(len(SEGMENTS),9)
        validate_segments(['LeftUpperArm','RightLowerLeg','Spine'])
        for values in ([],['Spine']*2,['Spine','LeftUpperArm','LeftForearm','RightForearm'],['Pelvis']):
            with self.assertRaises(ValueError):validate_segments(values)

    def test_imu_reference_reversal_preserves_offset_sign(self):
        with tempfile.TemporaryDirectory() as directory:
            cap=Path(directory).resolve();raw=([[]]*7,['Timestamp','value'],np.zeros((3,2)))
            for reference,target in [('n','m'),('m','n')]:
                output=cap/reference;output.mkdir()
                report=dict(lag_samples=241,offset_seconds=2.41)
                with patch.object(pair,'devices',return_value=ENTRIES),patch.object(pair,'owner',return_value=cap),patch.object(pair,'signature',return_value='source'),patch.object(pair,'estimate_imu',return_value=(report,10_000_000_000,raw)):
                    state=pair.execute_pair(cap,[imu(reference,target)],0,None,output,lambda _:None)
                self.assertEqual(int(state['origins_ns']['n'])-int(state['origins_ns']['m']),2_410_000_000)
                self.assertEqual(state['time_reference'],'UTC' if reference=='n' else 'MEVA elapsed')
                self.assertTrue((cap/state['aligned_meva']).is_file())
                self.assertEqual(state['pairs'][0]['result']['offset_seconds'],-2.41 if reference=='n' else 2.41)

    def test_mp_reads_aligned_preprocessing_meva(self):
        with tempfile.TemporaryDirectory() as directory:
            cap=Path(directory).resolve();(cap/'output').mkdir();(cap/'aligned.csv').touch()
            first=dict(imu(),result={'offset_seconds':-2.41})
            previous=dict(pairs=[first],origins_ns={'m':'1000000000','n':'3410000000'},aligned_meva='aligned.csv')
            second=dict(reference='m',target='v',method='mp',signals=[],segments=['RightUpperArm'])
            import pandas as pd
            pose=pd.DataFrame({'video_time_s':[0,.1,.2]})
            def analyze(video,meva,cache,segments,progress):
                self.assertEqual(meva,cap/'aligned.csv')
                self.assertEqual(segments,['RightUpperArm'])
                return dict(combined_offset_s=-2.9),pose,cap/'converted.mp4'
            with patch.object(pair,'devices',return_value=ENTRIES),patch.object(pair,'owner',return_value=cap),patch.object(pair,'signature',return_value='source'),patch.object(pair,'analyze_video',side_effect=analyze):
                state=pair.execute_pair(cap,[imu(),second],1,previous,cap/'output',lambda _:None)
            self.assertEqual(state['origins_ns']['v'],'-1900000000')
            changed=imu();changed['signals']=['acc']
            with patch.object(pair,'devices',return_value=ENTRIES):
                with self.assertRaisesRegex(ValueError,'earlier pair changed'):
                    pair.execute_pair(cap,[changed,second],1,previous,cap/'output',lambda _:None)

    def test_selected_mp_signal_recovers_both_offset_signs(self):
        for offset in [-1.23,1.37]:
            pose,meva,velocity=fixture(offset)
            with patch('server.multimodal.selected_pose_sync.gyro_magnitude',return_value=velocity):
                result=estimate_selected(pose,meva,1920,1080,['RightUpperArm'])
            self.assertLess(abs(result['combined_offset_s']-offset),.08)
            self.assertEqual(result['selected_segments'],['RightUpperArm'])

    def test_selected_invisible_side_is_not_silently_replaced(self):
        pose,meva,velocity=fixture(0)
        with patch('server.multimodal.selected_pose_sync.gyro_magnitude',return_value=velocity):
            with self.assertRaisesRegex(ValueError,'LeftUpperArm'):
                estimate_selected(pose,meva,1920,1080,['LeftUpperArm'])
