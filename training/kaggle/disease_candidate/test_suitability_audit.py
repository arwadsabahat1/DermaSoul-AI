import ast,hashlib,json
from pathlib import Path
import sys,tempfile,unittest
from PIL import Image,ImageDraw
import audit_suitability as auditor
import build_suitability_job


class SuitabilityTests(unittest.TestCase):
    def test_low_information_flag_does_not_delete_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'image.png';Image.new('RGB',(240,240),'white').save(source)
            before=auditor.digest(source);result=auditor.measure(source,root/'preview.jpg')
            self.assertIn('low_information_candidate',result['flags'])
            self.assertEqual(auditor.digest(source),before)
            with Image.open(root/'preview.jpg') as thumbnail:self.assertEqual(thumbnail.size,(240,240))

    def test_complete_inventory_keeps_membership_and_requires_visual_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);data=root/'data';data.mkdir();image=data/'photo.png'
            generated=Image.new('RGB',(160,160),'#567');ImageDraw.Draw(generated).rectangle((20,20,120,120),fill='#c94');generated.save(image)
            row={'path':'photo.png','sha256':auditor.digest(image),'label':'Acne','label_index':0}
            manifest={'samples':{'train':[row],'validation':[],'test':[]}}
            path=root/'manifest.json';path.write_text(json.dumps(manifest))
            report=auditor.audit(path,data,root/'out',auditor.split_signature(manifest))
            self.assertTrue(report['complete']);self.assertFalse(report['visual_review_complete'])
            self.assertEqual(report['automatic_exclusions'],0)
            self.assertEqual(report['source_hashes_verified'],1)
            self.assertEqual(json.loads((root/'out/index.json').read_text())['images'][0]['sha256'],row['sha256'])
            row['path']='../outside.png';path.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):auditor.audit(path,data,root/'unsafe',auditor.split_signature(manifest))

    def test_private_cpu_job_preserves_split_and_has_no_training(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary)/'job';source,plan=build_suitability_job.build(folder)
            ast.parse(source);metadata=json.loads((folder/'kernel-metadata.json').read_text())
            self.assertTrue(metadata['is_private']);self.assertFalse(metadata['enable_gpu'])
            self.assertFalse(metadata['enable_internet']);self.assertFalse(plan['automatic_exclusions'])
            self.assertEqual(plan['images'],14822)
            self.assertEqual(metadata['title'].lower().replace(' ','-'),metadata['id'].split('/')[1])
        self.assertNotIn('torch',sys.modules)


if __name__=='__main__':unittest.main()
