"""PRIO 127 a F4 (R75, spec bbs_netx.md 3.1, bbs_fwdneg.md 3.4): FWDNEG drafts and the last results over a restart
in bbs_fwdneg.json (0600, atomic, at most 20 drafts, 14 days, the last 50 results); never a secret, a code or a
challenge in the file; a damaged file is set aside. Invented calls MD<n>xxx, invented secrets."""

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import shutil
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_fwdneg_store as st
from tests.test_bbs_fwdneg import B, PW
from tests.test_bbs_fwdneg_main import box

CODE = 'K7MPQ2XR'


def draft(call=B, **kw):
    return dict(dict(call=call, side='A', haddr=f'{call}.#AB.DEU.EU', path=['MD7NOD'], bin=['B'], pn=True, bl=False,
                     dist_out=['DEU'], topic_out=[], window='22:00-06:00', source='fwdneg'), **kw)


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='p127a')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = [1.8e9]
        self.clock = lambda: self.now[0]

    def store(self):
        return st.FwdNegStore(self.dir, clock=self.clock)

    def file(self):
        with open(os.path.join(self.dir, st.FILE_NAME), encoding='utf-8') as fh:
            return fh.read()


class TestStore(Folder):
    def test_restart_keeps_drafts_and_results(self):
        s = self.store()
        s.add_draft(draft())
        s.add_result(B, 'A', 'done')
        self.assertTrue(s.flush())
        again = self.store()
        self.assertEqual([d['call'] for d in again.drafts()], [B])
        self.assertEqual(again.drafts()[0]['haddr'], f'{B}.#AB.DEU.EU')
        self.assertEqual([(r['call'], r['result']) for r in again.results()], [(B, 'done')])

    @unittest.skipIf(os.name == 'nt', 'file modes')
    def test_file_mode_0600(self):
        s = self.store()
        s.add_draft(draft())
        s.flush()
        mode = stat.S_IMODE(os.stat(os.path.join(self.dir, st.FILE_NAME)).st_mode)
        self.assertEqual(mode, 0o600)

    def test_never_a_secret_in_the_file(self):
        s = self.store()
        s.add_draft(draft(secret=PW, code=CODE, challenge='1234567890', password=PW, sf_pw=PW))
        s.add_result(B, 'B', 'NO auth')
        s.flush()
        text = self.file()
        for secret in (PW, CODE, '1234567890', 'password', 'secret', 'challenge', 'code'):
            self.assertNotIn(secret, text)
        self.assertEqual(set(json.loads(text)['drafts'][0]), set(st.DRAFT_KEYS))

    def test_bounds(self):
        s = self.store()
        for i in range(st.DRAFTS_MAX + 5):
            s.add_draft(draft(call=f'MD{i % 9 + 1}B{i:02d}'))
        for i in range(st.RESULTS_MAX + 7):
            s.add_result(f'MD1B{i:02d}', 'A', 'timeout')
        self.assertEqual(len(s.drafts()), st.DRAFTS_MAX)
        self.assertEqual(len(s.results()), st.RESULTS_MAX)
        s.add_draft(draft(call='MD9B99', haddr='X' * 300, path=['P'] * 100))
        last = s.drafts()[-1]
        self.assertEqual((len(last['haddr']), len(last['path'])), (st.TEXT_MAX, st.LIST_MAX))

    def test_one_draft_per_call_and_expiry(self):
        s = self.store()
        s.add_draft(draft(window='00:00-01:00'))
        s.add_draft(draft(window='02:00-03:00'))
        self.assertEqual([d['window'] for d in s.drafts()], ['02:00-03:00'])
        self.now[0] += st.DRAFT_DAYS * 86400 + 1
        self.assertEqual(s.drafts(), [])
        s.flush()
        self.assertEqual(json.loads(self.file())['drafts'], [])

    def test_drop(self):
        s = self.store()
        s.add_draft(draft())
        self.assertTrue(s.drop_draft(B.lower()))
        self.assertFalse(s.drop_draft(B))

    def test_broken_file_is_set_aside(self):
        for content in ('{kaputt', '[]', json.dumps({'v': 99}), json.dumps({'v': 1, 'drafts': 5})):
            with self.subTest(content=content):
                path = os.path.join(self.dir, st.FILE_NAME)
                with open(path, 'w', encoding='utf-8') as fh:
                    fh.write(content)
                with self.assertLogs(st.BBS_LOG, 'WARNING'):
                    s = self.store()
                self.assertEqual((s.drafts(), s.results()), ([], []))
                self.assertFalse(os.path.exists(path))
                self.assertTrue([n for n in os.listdir(self.dir) if n.startswith(st.FILE_NAME + '.broken-')])
                self.now[0] += 1
        self.assertTrue(self.store().add_draft(draft()))

    def test_no_file_without_persist(self):
        s = st.FwdNegStore(self.dir, persist=False)
        s.add_draft(draft())
        self.assertTrue(s.flush())
        self.assertEqual(os.listdir(self.dir), [])


class TestBox(Folder):
    def box(self, persist=True):
        b = box()
        b._fwdneg_persist = persist
        b._port_handler = SimpleNamespace(api=mock.Mock())
        p = mock.patch('cfg.constant.CFG_bbs_data_path', self.dir)
        p.start()
        self.addCleanup(p.stop)
        return b

    def test_draft_over_a_restart(self):
        b = self.box()
        self.assertTrue(b.fwdneg_draft(draft()))
        b._fwdneg_flush()
        again = self.box()
        self.assertEqual([d['call'] for d in again.get_fwdneg_drafts()], [B])
        self.assertTrue(again.drop_fwdneg_draft(B))
        self.assertEqual(again.get_fwdneg_drafts(), [])

    def test_a_box_without_init_writes_nothing(self):
        b = self.box(persist=False)
        b.fwdneg_draft(draft())
        b._fwdneg_flush()
        self.assertEqual(os.listdir(self.dir), [])

if __name__ == '__main__':
    unittest.main()
