import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.source_streams import csv_info, source_streams


class SourceStreamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cap = Path(self.temp.name)/'2610230001'
        self.cap.mkdir()
        self.write('metadata.json', json.dumps({'title':'test','meva_source':{'file':'sources/meva_a/a.csv'},'preparation_status':'synchronization_pending'}))
        self.write('sources/source.json', json.dumps({'sources':{'meva_a':{'type':'MEVA','note':'keep'},'neon_a':{'type':'NEON','note':'neon'},'video_a':{'type':'VIDEO','note':'video'}}}))
        self.write('sources/meva_a/a.csv','Time Info,Date,Time\n,23.10.2026,11:34:37\n\nFrame,Pelvis_q_gs_w\n0,1\n1,1\n')
        for name in ('gaze','imu'):
            self.write('sources/neon_a/'+name+'.csv','timestamp [ns],x\n1792722864000000000,1\n1792722864010000000,2\n')
        self.write('sources/video_a/a.MTS','not video')

    def write(self, path, content):
        file=self.cap/path;file.parent.mkdir(parents=True,exist_ok=True);file.write_text(content,encoding='utf-8')

    def tearDown(self):
        self.temp.cleanup()

    def test_presets_counts_note_and_source_start(self):
        with patch('server.source_streams.video_info', return_value={'sampling_rate_hz':29.97,'frame_count':None,'duration_seconds':2,'start_time':None}):
            data=source_streams(self.cap)
        motion=data['recordings'][0]['streams'][0]
        self.assertEqual((motion['sampling_rate_hz'],motion['frame_count']), (100,2))
        self.assertEqual(motion['start_time'],'2026-10-23 11:34:37')
        self.assertEqual(data['recordings'][0]['note'],'keep')
        sensors={s['data_type']:s for s in data['recordings'][1]['streams']}
        self.assertEqual(sensors['Head IMU']['sampling_rate_hz'],125)
        self.assertEqual(sensors['Gaze']['sampling_rate_hz'],200)
        self.assertTrue(sensors['Gaze']['start_time'].endswith('UTC'))
        self.assertEqual(data['recordings'][2]['name'],'a')
        self.assertIsNone(data['recordings'][2]['streams'][0]['frame_count'])

    def test_bad_csv_is_isolated_and_original_untouched(self):
        self.write('sources/neon_a/gaze.csv','invalid')
        before=(self.cap/'sources/neon_a/gaze.csv').read_bytes()
        with patch('server.source_streams.video_info',side_effect=ValueError('bad movie')):
            data=source_streams(self.cap)
        sensors={s['data_type']:s for s in data['recordings'][1]['streams']}
        self.assertEqual(sensors['Gaze']['status'],'unavailable')
        self.assertEqual(sensors['Head IMU']['status'],'ready')
        self.assertEqual(before,(self.cap/'sources/neon_a/gaze.csv').read_bytes())

    def test_cache_invalidates_when_file_changes(self):
        file=self.cap/'sources/meva_a/a.csv';stat=file.stat()
        first=csv_info(str(file),stat.st_size,stat.st_mtime_ns,100,True)
        with file.open('a') as stream:stream.write('2,1\n')
        stat=file.stat();second=csv_info(str(file),stat.st_size,stat.st_mtime_ns,100,True)
        self.assertEqual(first['frame_count'],2);self.assertEqual(second['frame_count'],3)

    def test_duplicate_reads_shared_sources(self):
        clone=self.cap.parent/'2610230002';clone.mkdir()
        (clone/'metadata.json').write_text(json.dumps({'title':'clone','source_reference':{'owner_capsule_id':self.cap.name}}))
        with patch('server.source_streams.video_info',side_effect=ValueError('bad movie')):
            data=source_streams(clone)
        self.assertEqual(data['recordings'][0]['streams'][0]['frame_count'],2)

if __name__=='__main__':unittest.main()
