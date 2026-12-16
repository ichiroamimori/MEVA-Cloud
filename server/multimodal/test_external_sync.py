import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from .external_sync import estimate
from .preparation import identifier

def fixture(offset,arms=True,static=False):
    tv=np.arange(0,26,1/30);tm=np.arange(0,29,.01)
    def velocity(t):
        return sum(a*np.exp(-.5*((t-c)/w)**2) for c,w,a in [(3,.2,1),(7,.4,.8),(10,.2,1.1),(15,.3,.7),(18,.2,1.3),(22,.4,1)])
    angle=np.cumsum(velocity(tv))/30*.18 if not static else np.ones(len(tv))*.1
    values=dict(video_time_s=tv,pose_found=np.ones(len(tv)),trunk_lean_2d_deg=np.rad2deg(angle))
    for side in ['left','right']:
        for part in ['shoulder','elbow','wrist','hip']:
            name=side+'_'+part;values[name+'_visibility']=np.ones(len(tv)) if side=='right' or part in ['shoulder','hip'] else np.zeros(len(tv))
            values[name+'_x']=np.full(len(tv),.5);values[name+'_y']=np.full(len(tv),.6 if part=='hip' else .3)
        values[side+'_elbow_angle_2d_deg']=np.rad2deg(angle)
    values['right_elbow_x']=.5+.15*np.cos(angle);values['right_elbow_y']=.3+.15*np.sin(angle)*1920/1080
    if not arms:
        for side in ['left','right']:
            for part in ['elbow','wrist']:values[side+'_'+part+'_visibility']=np.zeros(len(tv))
    return pd.DataFrame(values),pd.DataFrame({'Timestamp':tm}),velocity(tm-offset)

class ExternalSyncTests(unittest.TestCase):
    def test_offset_sign_is_estimated_not_fixed(self):
        for offset in [-1.23,1.37]:
            pose,meva,gyro=fixture(offset)
            with patch('server.multimodal.external_sync.core.gyro_magnitude',return_value=gyro):
                result,_=estimate(pose,meva,1920,1080)
            self.assertLess(abs(result['combined_offset_s']-offset),.08)
            self.assertIn('right_upper_arm',result['supported_arm_signals'])
    def test_no_visible_arm_is_rejected(self):
        pose,meva,gyro=fixture(0,arms=False)
        with patch('server.multimodal.external_sync.core.gyro_magnitude',return_value=gyro):
            with self.assertRaises(ValueError):estimate(pose,meva,1920,1080)
    def test_static_recording_is_rejected(self):
        pose,meva,gyro=fixture(0,static=True)
        with patch('server.multimodal.external_sync.core.gyro_magnitude',return_value=gyro):
            with self.assertRaises(ValueError):estimate(pose,meva,1920,1080)
    def test_source_ids_are_readable_and_safe(self):
        self.assertEqual(identifier('NEON take 5'),'NEON_take_5')
        with self.assertRaises(ValueError):identifier('..')

if __name__=='__main__':unittest.main()
