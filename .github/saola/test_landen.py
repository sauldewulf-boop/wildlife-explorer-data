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
        self.assertIn('cc=NO', self.output.read_text(encoding='utf8'))
        self.assertEqual(json.loads(self.index.read_bytes())['DE']['status'], 'bestaat al')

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


if __name__ == '__main__':
    unittest.main()
