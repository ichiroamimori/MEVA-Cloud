import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
import numpy as np
from server.capsule_data import owner,inventory,effective_meva,require_run_rate,require_target_robot
from server.api.capsule_delivery_api import capsule_assets, delivery_context, export_prefix
from server.api.source_upload_api import details,duplicate,CapsuleCreate,SourceStart,FileSpec,start
from server.api.capsule_api import delete_capsule
from server.api.retarget_config_api import _capsule_runtime_context
from server.multimodal.storage import inputs

class CapsuleDataTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()/'workspace'
        self.env=patch.dict(os.environ,{'MEVA_WORKSPACE_ROOT':str(self.root)});self.env.start()
        self.cap=self.root/'users/local_user/capsules/2610230001';self.cap.mkdir(parents=True)
        self.meta={'capsule_id':self.cap.name,'title':'test','note':'keep','preparation_status':'synchronized','modalities':['MEVA','NEON','VIDEO'],'sources':[{'id':'meva_test'}],'meva_source':{'file':'sources/meva_test/test.csv','sampling_rate_hz':100,'header_row_1based':8}}
        self.write('metadata.json',self.meta)
        self.write('sources/source.json',{'sources':{'meva_test':{'type':'MEVA','note':'MEVAです'},'neon_test':{'type':'NEON','note':'NEONです'},'video_test':{'type':'VIDEO','note':'VIDEOです'}}})
        for f in ['sources/meva_test/test.csv','sources/neon_test/imu.csv','sources/video_test/video.MTS','capsule/sync_test.csv']:
            p=self.cap/f;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('sample',encoding='utf-8')
        self.write('capsule/capsule.json',{'preparation_status':'synchronized','files':{'meva':'sync_test.csv'},'timeline':{'sampling_rate_hz':30,'frame_count':627,'duration_seconds':20.9},'preprocessing':{'owner_capsule_id':self.cap.name,'files':[]}})
    def write(self,relative,value):
        p=self.cap/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value),encoding='utf-8')
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def test_inventory_and_effective_grid(self):
        d=inventory(self.cap);self.assertTrue(d['synchronized']);self.assertEqual(len(d['sources']),3);self.assertEqual(d['sources'][2]['name'],'video.MTS')
        cap,s=effective_meva(self.cap);self.assertEqual(cap,self.cap);self.assertEqual(s['sampling_rate_hz'],30);self.assertTrue(s['capsule_grid'])
        ctx=_capsule_runtime_context(self.cap.name,'g1_29dof');self.assertEqual(ctx['frame_range'],{'start':0,'stop':627,'step':1});self.assertEqual(ctx['sampling']['rate_fps'],30)
    def test_binary_uses_synchronized_csv_not_original(self):
        import csv
        from server.retarget.viewer_data import generate_meva_viewer_bin,read_viewer_bin
        from server.retarget.meva_schema import MEVA_GCP_COLUMN_INDICES,MEVA_POSITION_COLUMN_INDICES
        width=max(MEVA_GCP_COLUMN_INDICES.values())+1
        header=[f'unused_{i}' for i in range(width)]
        for i,c in enumerate('wxyz'):header[i]='Pelvis_q_gs_'+c
        for i,c in zip(MEVA_POSITION_COLUMN_INDICES['Pelvis'],'xyz'):header[i]='Pelvis_g_'+c
        row=['0']*width;row[0]='1'
        self.meta['meva_source']['header_row_1based']=1;self.write('metadata.json',self.meta)
        with (self.cap/'capsule/sync_test.csv').open('w',newline='',encoding='utf-8') as f:
            writer=csv.writer(f);writer.writerow(header);writer.writerows([row]*3)
        cfg=_capsule_runtime_context(self.cap.name,'g1_29dof')
        binfile=generate_meva_viewer_bin(self.root.parent,self.cap.name,cfg)
        meta,arrays=read_viewer_bin(binfile)
        self.assertEqual(meta['fps'],30);self.assertEqual(meta['frame_count'],3)
        self.assertEqual(binfile.name,'sync_test.bin')
    def test_rate_mismatch_rejected(self):
        require_run_rate(self.cap,{'sampling':{'rate_fps':30}})
        with self.assertRaises(ValueError):require_run_rate(self.cap,{'sampling':{'rate_fps':60}})
    def test_existing_main_results_are_listed_before_robot_is_fixed(self):
        for variant, manufacturer, model in (("g1_29dof", "unitree", "g1"), ("k1_22dof", "booster", "k1")):
            result = self.cap / "retarget" / variant / "2611010001" / "2611010001-01"
            result.mkdir(parents=True)
            stem = result / "2611010001-01_main"
            np.savez(stem.with_suffix(".npz"), fps=30, root_pos=np.zeros((6, 3)))
            stem.with_suffix(".pkl").touch()
            stem.with_name(stem.name + "_config.json").write_text(json.dumps({
                "robot": {"manufacturer": manufacturer, "model": model, "variant": variant},
                "note": "existing result",
            }), encoding="utf-8")
            if variant == "g1_29dof":
                self.assertEqual(details(self.cap.name)["target_robot"]["variant"], variant)
                self.assertEqual(delivery_context(self.cap.name)["target_robot"]["variant"], variant)
                require_target_robot(self.cap, variant)
                with self.assertRaisesRegex(ValueError, "CAPSULE"):
                    require_target_robot(self.cap, "k1_22dof")

        context = delivery_context(self.cap.name)
        self.assertIsNone(context["target_robot"])
        self.assertCountEqual([row["robot_variant"] for row in context["results"]], ["g1_29dof", "k1_22dof"])
        self.assertTrue(all(row["note"] == "existing result" for row in context["results"]))
        self.assertNotIn("target_robot", json.loads((self.cap / "metadata.json").read_text(encoding="utf-8")))

        self.meta["target_robot"] = {"variant": "k1_22dof"}
        self.write("metadata.json", self.meta)
        context = delivery_context(self.cap.name)
        self.assertEqual([row["robot_variant"] for row in context["results"]], ["k1_22dof"])

    def test_export_names_preserve_valid_titles_and_skip_missing_assets(self):
        self.assertEqual(export_prefix(self.cap.name, "撮影 + take 5"), self.cap.name + "_撮影 + take 5")
        prefix = export_prefix(self.cap.name, " take:5/右? ")
        self.assertEqual(prefix, self.cap.name + "_take_5_右_")
        (self.cap / "capsule" / "right.mp4").touch()
        (self.cap / "capsule" / "external.mp4").touch()
        assets = capsule_assets(self.cap, {
            "files": {"wrist_view_right": "right.mp4", "wrist_view_left": "missing.mp4"},
            "external_videos": [{"file": "external.mp4", "index": 2, "synchronized": True}],
        }, prefix)
        self.assertEqual([row[2] for row in assets], [
            f"{prefix}_RightWristView.mp4", f"{prefix}_ExternalView3.mp4",
        ])

    def test_duplicate_references_without_copy_and_protects_owner(self):
        d=duplicate(self.cap.name,CapsuleCreate(title='copy',note='new'));clone=self.cap.parent/d['id']
        self.assertEqual([p.name for p in clone.iterdir()],['metadata.json']);self.assertEqual(owner(clone),self.cap)
        result=inventory(clone);self.assertFalse(result['synchronized']);self.assertIsNone(result['timeline']);self.assertEqual(len(result['sources']),3)
        meva,neon,_=inputs(clone);self.assertEqual(meva,self.cap/'sources/meva_test/test.csv');self.assertEqual(neon,self.cap/'sources/neon_test')
        with self.assertRaises(HTTPException) as e:delete_capsule(self.cap.name)
        self.assertEqual(e.exception.status_code,409);self.assertTrue(self.cap.exists())
        with self.assertRaises(HTTPException):start(SourceStart(capsule_id=self.cap.name,type='VIDEO',files=[FileSpec(path='a.mp4',size=1)]))
        delete_capsule(clone.name);self.assertTrue(self.cap.exists())
    def test_clone_of_clone_flattens_reference(self):
        first=duplicate(self.cap.name,CapsuleCreate(title='one'));second=duplicate(first['id'],CapsuleCreate(title='two'))
        self.assertEqual(owner(self.cap.parent/second['id']),self.cap)
    def test_invalid_or_circular_reference_rejected(self):
        self.meta['source_reference']={'owner_capsule_id':'../../escape'};self.write('metadata.json',self.meta)
        with self.assertRaises(ValueError):owner(self.cap)
    def test_legacy_meva_remains_available(self):
        self.meta['preparation_status']='meva_ready';self.write('metadata.json',self.meta);self.write('sources/source.json',{'sources':{'meva_test':{'type':'MEVA','note':''}}})
        d=inventory(self.cap);self.assertFalse(d['synchronized']);self.assertTrue(d['retarget_available']);self.assertTrue(d['legacy_meva'])
        _,s=effective_meva(self.cap);self.assertEqual(s['sampling_rate_hz'],100);self.assertNotIn('capsule_grid',s)
if __name__=='__main__':unittest.main()
