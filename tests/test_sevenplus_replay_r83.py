"""
7PLUS replay against a real collection (KOORDINATION>TESTWACHE-241/242, user 01.01.2027). The collection is
confidential and never in the repo: POPT_FUNK_7PLUS_KORPUS is the path of a JSON list, every entry has 'msg' =
Base64 of one mail text. Without the variable the module is skipped (it never runs red in a full run).
Checks (tests/sevenplus_replay_checks.py): every file decoded from all mails, complete files complete and verified
without errors and warnings, size, ZIP/RAR/JPG heads, round trip; the incomplete file names exactly its missing
parts; order, duplicates, str/bytes, text around, line ends, one changed character, one part removed.
Output: counters and file extensions only ('datei_07'), never names, calls or content.
Optional: POPT_FUNK_7PLUS_DATEIEN / POPT_FUNK_7PLUS_UNVOLLST = expected number of files / incomplete files.
"""
import base64
import json
import os
import unittest

from tests.sevenplus_replay_checks import Corpus, ReplayChecks

KORPUS = os.environ.get('POPT_FUNK_7PLUS_KORPUS', '')


def _int_env(name):
    value = os.environ.get(name, '')
    return int(value) if value.isdigit() else None


@unittest.skipUnless(KORPUS, 'POPT_FUNK_7PLUS_KORPUS not set (the real 7PLUS collection stays outside the repo)')
class TestSevenPlusReplay(ReplayChecks, unittest.TestCase):
    def test_replay(self):
        with open(KORPUS, 'rb') as fh:
            entries = json.load(fh)
        self.assertIsInstance(entries, list)
        mails = [base64.b64decode(e['msg']) for e in entries]
        self.assertTrue(mails, 'empty collection')
        corpus = Corpus(mails)
        complete, incomplete = self.run_all(corpus, want_files=_int_env('POPT_FUNK_7PLUS_DATEIEN'),
                                            want_incomplete=_int_env('POPT_FUNK_7PLUS_UNVOLLST'))
        print(f'\n7PLUS replay: {len(mails)} mails, {len(corpus.files)} files, {complete} complete, '
              f'{incomplete} incomplete')


if __name__ == '__main__':
    unittest.main()
