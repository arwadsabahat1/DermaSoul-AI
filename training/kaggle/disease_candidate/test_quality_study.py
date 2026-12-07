"""Data leakage and candidate-selection regressions; never load model runtimes."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

from build_training_quality_export import BASE, RUN
from freeze_training_quality_selection import clean_manifest, signature
from run_quality_study import select_trial, restore_manifests
import build_quality_study


class QualitySelectionTests(unittest.TestCase):
    def setUp(self):
        self.original=json.loads((BASE/'runs/data-audit-20261129-v2/approved-manifest.json').read_text())
        self.review=json.loads((RUN/'training-visual-review.json').read_text())
        self.rows=json.loads((RUN/'review/index.json').read_text())['rows']
        self.links=json.loads((RUN/'confirmed-training-links-v2.json').read_text())

    def test_cleaning_is_training_only_and_does_not_change_labels_or_sources(self):
        cleaned,removed=clean_manifest(self.original,self.rows,self.review,self.links)
        self.assertEqual(cleaned['samples']['validation'],self.original['samples']['validation'])
        self.assertEqual(cleaned['samples']['test'],self.original['samples']['test'])
        original_rows={r['path']:r for r in self.original['samples']['train']}
        self.assertTrue(all(r==original_rows[r['path']] for r in cleaned['samples']['train']))
        self.assertEqual(len(removed),30)
        self.assertEqual(len(cleaned['samples']['train']),11356)

    def test_incomplete_review_changed_hash_and_evaluation_exclusion_are_rejected(self):
        partial=copy.deepcopy(self.review);partial['all_selected_images_reviewed']=False
        with self.assertRaises(AssertionError):clean_manifest(self.original,self.rows,partial,self.links)
        changed=copy.deepcopy(self.review);changed['exclusions'][0]['sha256']='0'*64
        with self.assertRaises(AssertionError):clean_manifest(self.original,self.rows,changed,self.links)
        wrong=copy.deepcopy(self.review)
        wrong['exclusions'][0].update(self.original['samples']['validation'][0])
        with self.assertRaises(KeyError):clean_manifest(self.original,self.rows,wrong,self.links)

    def test_conflicting_duplicate_labels_are_quarantined_without_voting(self):
        changed=copy.deepcopy(self.original)
        a,b=next((d['a'],d['b']) for d in self.links['decisions'] if d['strict_photo_composition_match'])
        rows=copy.deepcopy(self.rows)
        rows[b]['label']='Acne' if rows[a]['label']!='Acne' else 'Eczema'
        for r in changed['samples']['train']:
            if r['path']==rows[b]['path']:r['label']=rows[b]['label']
        cleaned,removed=clean_manifest(changed,rows,self.review,self.links)
        removed_paths={r['path'] for r in removed}
        self.assertIn(rows[a]['path'],removed_paths);self.assertIn(rows[b]['path'],removed_paths)


class WinnerTests(unittest.TestCase):
    def test_compact_payload_preserves_the_exact_cleaned_manifest(self):
        original=json.loads((BASE/'runs/data-audit-20261129-v2/approved-manifest.json').read_text())
        cleaned=json.loads((RUN/'cleaned-training-manifest.json').read_text())
        removed=sorted({r['path'] for r in original['samples']['train']}-{r['path'] for r in cleaned['samples']['train']})
        payload={'original':original,'cleaning':{'removed_training_paths':removed,
            'metadata_updates':{'training_quality_policy':cleaned['training_quality_policy']}}}
        self.assertEqual(restore_manifests(payload),{'original':original,'cleaned':cleaned})
        payload['cleaning']['removed_training_paths'].append(original['samples']['validation'][0]['path'])
        with self.assertRaises(ValueError):restore_manifests(payload)

    def trial(self,name,accuracy=.77,f1=.74,cancer=.63,eczema=.7,test=.1):
        return {'name':name,'test_accuracy':test,'report':{'accuracy':accuracy,'macro_f1':f1,
            'per_class':[{'label':'Skin Cancer','recall':cancer},{'label':'Eczema','recall':eczema}]}}

    def test_higher_accuracy_with_important_class_regression_is_rejected(self):
        control=self.trial('control')
        for candidate in [self.trial('c',accuracy=.82,f1=.78,cancer=.6),
                          self.trial('c',accuracy=.82,f1=.78,eczema=.5),
                          self.trial('c',accuracy=.82,f1=.70)]:
            winner,eligibility=select_trial([control,candidate])
            self.assertEqual(winner['name'],'control');self.assertFalse(eligibility[0]['eligible'])

    def test_checkpoint_selection_ignores_test_score(self):
        rows=[self.trial('control',test=1),self.trial('cleaned',accuracy=.80,f1=.77,test=0)]
        self.assertEqual(select_trial(rows)[0]['name'],'cleaned')
        rows[0]['test_accuracy']=0;rows[1]['test_accuracy']=1
        self.assertEqual(select_trial(rows)[0]['name'],'cleaned')

    def test_job_changes_one_factor_per_comparison_and_preserves_guardrails(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary)/'job';plan=build_quality_study.build(folder)
            a,b,c=plan['trials']
            self.assertEqual([k for k in a if k!='name' and a[k]!=b[k]],['data'])
            self.assertEqual([k for k in b if k!='name' and b[k]!=c[k]],['epochs'])
            self.assertEqual(plan['original_counts']['validation'],2021)
            self.assertEqual(plan['cleaned_counts']['validation'],2021)
            self.assertEqual(plan['cleaned_counts']['test'],1415)
            self.assertFalse(plan['application_activation'])
            meta=json.loads((folder/'kernel-metadata.json').read_text())
            self.assertTrue(meta['is_private'] and meta['enable_gpu'])
            self.assertEqual(meta['title'].lower().replace(' ','-'),meta['id'].split('/')[1])
        self.assertNotIn('torch',sys.modules)


if __name__=='__main__':unittest.main()
