"""Offline checks for the GitHub country queue. No requests or credentials."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import landen


class IntakeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.index = base / 'landen.json'
        self.summary = base / 'summary'
        self.output = base / 'output'
        self.enterContext(patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(self.summary),
                                     GITHUB_OUTPUT=str(self.output)))
        self.enterContext(patch.object(landen, 'INDEX', self.index))
        self.enterContext(patch.object(landen, 'PROBE', False))
        self.last = self.enterContext(patch.object(landen, 'last', return_value={}))

    def submit(self, text):
        os.environ['LANDEN'] = text
        landen.intake()
        return self.output.read_text(encoding='utf8').splitlines()

    def test_partial_request(self):
        self.assertEqual(self.submit('NO, DE, SW, FI, IS; no\nsw'), ['work=true', 'save=true'])
        self.assertEqual(list(json.loads(self.index.read_bytes())), ['NO', 'DE', 'FI', 'IS'])
        self.assertIn('overgeslagen: SW.', self.summary.read_text(encoding='utf8'))
        with patch.object(landen, 'catalogues', return_value={'DE'}):
            landen.select()
        self.assertIn('matrix=["NO","FI","IS"]', self.output.read_text(encoding='utf8'))
        self.assertEqual(json.loads(self.index.read_bytes())['DE']['status'], 'bestaat al')

    def test_four_countries_and_existing_are_skipped(self):
        self.submit('BJ BF CV CI GM GH GN GW')
        with patch.object(landen, 'catalogues', return_value={'GM'}):
            landen.select()
        self.assertIn('matrix=["BJ","BF","CV","CI"]', self.output.read_text(encoding='utf8'))
        self.assertEqual(json.loads(self.index.read_bytes())['GM']['status'], 'bestaat al')

    def test_invalid_only_does_not_resume_or_save(self):
        self.assertEqual(self.submit('SW ZZ'), ['work=false', 'save=false'])
        self.last.assert_not_called()
        self.assertFalse(self.index.exists())
        self.assertIn('SW, ZZ', self.summary.read_text(encoding='utf8'))

    def test_summary_lists_even_codes_beyond_the_short_warning(self):
        self.submit('DK ' + ' '.join(f'BAD{i}' for i in range(55)))
        self.assertIn('BAD54', self.summary.read_text(encoding='utf8'))

    def test_blank_resumes_queue(self):
        self.last.return_value = {'NO': {'status': 'GBIF', 'tries': 2}}
        self.assertEqual(self.submit('  '), ['work=true', 'save=true'])
        self.assertEqual(json.loads(self.index.read_bytes()), self.last.return_value)
        self.assertFalse(self.summary.exists())

    def test_mixed_with_previous_queue(self):
        self.last.return_value = {'IS': {'status': 'GBIF'}, 'FI': {'status': 'controle nodig'}}
        self.submit('SW,FI;is SE')
        state = json.loads(self.index.read_bytes())
        self.assertEqual(list(state), ['IS', 'FI', 'SE'])
        self.assertEqual(state['FI']['status'], 'hervatten')
        self.assertEqual(state['IS']['status'], 'GBIF')

    def test_untrusted_text_and_non_ascii_codes(self):
        self.assertEqual(self.submit('::error:: <script> %0A \u00df DK'), ['work=true', 'save=true'])
        self.assertEqual(list(json.loads(self.index.read_bytes())), ['DK'])
        report = self.summary.read_text(encoding='utf8')
        for raw in ('::error::', '<script>', '%0A'):
            self.assertNotIn(raw, report)

    def test_separator_only_does_not_resume(self):
        self.assertEqual(self.submit(' ,; '), ['work=false', 'save=false'])
        self.last.assert_not_called()


class RecoveryTest(unittest.TestCase):
    def test_completed_status_wins_over_newer_artifact_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            state={'BJ': {'version':'2026.12.27.addbj1','status':'GBIF','run':42,'tries':1}}
            def api(path):
                suffix='stand' if 'stand' in path else 'lijst'
                return {'artifacts':[{'id':10 if suffix=='stand' else 20,'expired':False,
                    'name':landen.PREFIX+'-'+suffix,'created_at':'2026-12-27T00:01:00Z' if suffix=='stand' else '2026-12-27T00:00:00Z','workflow_run':{'id':42,'head_branch':'main'}}]}
            def fetch(run,name,folder):
                self.assertEqual(name,landen.PREFIX+'-stand')
                folder.mkdir()
                (folder/'landen.json').write_text(json.dumps(state))
            with patch.object(landen,'BASE',base), patch.object(landen,'api',side_effect=api), \
                    patch.object(landen,'fetch',side_effect=fetch), patch.object(landen,'RUN',43):
                self.assertEqual(landen.last(),state)

    def test_run_execution_order_not_dispatch_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            state={'BJ': {'version':'2026.12.27.addbj1','status':'GBIF','run':41,'tries':2}}
            def api(path):
                if 'stand' not in path:
                    return {'artifacts': []}
                return {'artifacts':[{'name':landen.PREFIX+'-stand','expired':False,
                    'created_at':created,'workflow_run':{'id':run,'head_branch':'main'}}
                    for run,created in [(42,'2026-12-27T00:01:00Z'),(41,'2026-12-27T00:02:00Z')]]}
            def fetch(run,name,folder):
                self.assertEqual(run,41)
                folder.mkdir()
                (folder/'landen.json').write_text(json.dumps(state))
            with patch.object(landen,'BASE',base), patch.object(landen,'api',side_effect=api), \
                    patch.object(landen,'fetch',side_effect=fetch), patch.object(landen,'RUN',43):
                self.assertEqual(landen.last(),state)

    def test_partial_results_preserve_untouched_countries(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            state={cc:{'version':'2026.12.27.add'+cc.lower()+'1','status':'wacht'} for cc in ('BJ','BF','CV','CI')}
            names=[landen.PREFIX+'-data-BJ',landen.PREFIX+'-result-BJ',landen.PREFIX+'-data-BF']
            def fetch(run,name,folder):
                cc=name[-2:]
                folder.mkdir()
                row=dict(state[cc],status='GBIF',run=42,tries=1)
                (folder/'result.json').write_text(json.dumps({'country':cc,'row':row}))
            with patch.object(landen,'BASE',base), patch.object(landen,'fetch',side_effect=fetch), \
                    patch.object(landen,'api',return_value={'artifacts':[{'name':n,'expired':False} for n in names]}):
                result=landen.recover(42,state)
            self.assertEqual(list(result),['CV','CI','BJ','BF'])
            self.assertEqual(result['BJ']['tries'],1)
            self.assertEqual(result['BF']['run'],42)
            self.assertEqual(result['CV']['status'],'wacht')


if __name__ == '__main__':
    unittest.main()
