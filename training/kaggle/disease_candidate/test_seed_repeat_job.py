import ast
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zlib

import build_seed_repeat_job


class RepeatJobTests(unittest.TestCase):
    def test_new_seed_uses_identical_partitions_and_fresh_control(self):
        with tempfile.TemporaryDirectory() as temporary:
            source,plan=build_seed_repeat_job.build(Path(temporary)/'job')
            assignments={node.targets[0].id:node.value for node in ast.parse(source).body
                         if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)}
            manifest=json.loads(zlib.decompress(base64.b85decode(ast.literal_eval(assignments['MANIFEST_B85']))))
            self.assertEqual(plan['seed'],43)
            self.assertEqual(manifest['seed'],43)
            signature=hashlib.sha256(json.dumps(manifest['samples'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
            self.assertEqual(signature,plan['split_signature'])
            self.assertEqual([row['name'] for row in plan['trials']],['control','learning_rate'])
            first,second=[row['policy'] for row in plan['trials']]
            self.assertEqual([key for key in first if first[key]!=second[key]],['finetune_lr'])
            self.assertEqual(first['finetune_lr'],3e-5)
            self.assertEqual(second['finetune_lr'],1e-4)
            self.assertFalse(plan['test_evaluation'])
            self.assertFalse(plan['application_activation'])
            for name,content in ast.literal_eval(assignments['SOURCES']).items():
                self.assertEqual(hashlib.sha256(content.encode()).hexdigest(),plan['source_sha256'][name])
                compile(content,name,'exec')
            metadata=json.loads((Path(temporary)/'job/kernel-metadata.json').read_text())
            self.assertTrue(metadata['is_private'])
            self.assertEqual(metadata['title'].lower().replace(' ','-'),metadata['id'].split('/')[1])
        self.assertNotIn('torch',sys.modules)

    def test_existing_experiment_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary)/'job';folder.mkdir()
            sentinel=folder/'preserve.txt';sentinel.write_text('original')
            with self.assertRaises(FileExistsError):build_seed_repeat_job.build(folder)
            self.assertEqual(sentinel.read_text(),'original')


if __name__=='__main__':unittest.main()
