import unittest,tempfile,asyncio,json,os
from pathlib import Path
from unittest.mock import patch
import numpy as np
from .resampling import grid,interpolate,nearest_indices
from .synchronization import estimate_offset

class ProcessingTest(unittest.TestCase):
    def test_integer_epoch_grid(self):
        start=1792722864776622962;t=grid(start,start+22_000_000_000,30)
        self.assertEqual(int(t[0]),start);self.assertEqual(int(t[-1]),start+22_000_000_000)
        self.assertEqual(len(t),661);self.assertEqual(set(np.diff(t)),{33333333,33333334})
    def test_long_gaps_and_no_extrapolation(self):
        t=np.array([0,10,20,200,210,220],dtype=np.int64)*1_000_000
        target=np.array([-10,5,100,205,230],dtype=np.int64)*1_000_000
        y,valid=interpolate(t,np.c_[t/1e9],target)
        self.assertEqual(valid.tolist(),[False,True,False,True,False])
        self.assertAlmostEqual(y[1,0],.005);self.assertTrue(np.isnan(y[2,0]))
    def test_offset_sign_and_not_fixed(self):
        rng=np.random.default_rng(7);a=rng.normal(size=(1500,3))
        b=np.vstack([rng.normal(size=(37,3)),a,rng.normal(size=(20,3))])
        result=estimate_offset(a,b)
        self.assertEqual(result['lag_samples'],37)
    def test_static_rejected(self):
        with self.assertRaises(ValueError):estimate_offset(np.ones((1000,3)),np.ones((1100,3)))
    def test_nearest(self):
        self.assertEqual(nearest_indices(np.array([10,30,55]),np.array([10,29,40,54])).tolist(),[0,1,1,2])

class UploadTest(unittest.TestCase):
    def test_paths_rejected(self):
        from server.api.source_upload_api import relative
        from fastapi import HTTPException
        for value in ['../x','C:/x','/x','a\\b','a//b','a/../b','CON']:
            with self.assertRaises(HTTPException):relative(value)
    def test_empty_capsule_and_video_add(self):
        from server.api import source_upload_api as api
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'MEVA_WORKSPACE_ROOT':tmp}):
            cap=api.create(api.CapsuleCreate(title='Test',note='Capsule note'))['id']
            from server.api.capsule_api import capsule_summary
            empty=capsule_summary(Path(tmp)/'users/local_user/capsules'/cap)
            self.assertEqual(empty['modalities'],[])
            self.assertEqual(empty['preparation_status'],'empty')
            session=api.start(api.SourceStart(capsule_id=cap,type='VIDEO',note='VIDEOです',files=[api.FileSpec(path='camera/clip.mp4',size=4)]))['id']
            class Request:
                async def stream(self):yield b'test'
            asyncio.run(api.upload(session,0,Request()))
            result=api.complete(session)
            base=Path(tmp)/'users/local_user/capsules'/cap
            metadata=json.loads((base/'metadata.json').read_text(encoding='utf-8'))
            manifest=json.loads((base/'sources/source.json').read_text(encoding='utf-8'))
            self.assertEqual(metadata['note'],'Capsule note');self.assertEqual(manifest['sources'][result['source']]['note'],'VIDEOです')
            self.assertEqual((base/'sources'/result['source']/'clip.mp4').read_bytes(),b'test')
            self.assertEqual(api.complete(session),result)
            other=api.start(api.SourceStart(capsule_id=cap,type='VIDEO',files=[api.FileSpec(path='clip.mp4',size=4)]))['id']
            asyncio.run(api.upload(other,0,Request()));second=api.complete(other)
            self.assertNotEqual(result['source'],second['source'])

if __name__=='__main__':unittest.main()
