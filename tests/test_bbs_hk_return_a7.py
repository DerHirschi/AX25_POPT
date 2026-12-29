"""
A7 housekeeping spec 5: the return of a PN that has stood with no forward way for n days (off by default) - which
PN (noroute_due), the memory (once per BID, the day limit of SECURITY>BBS-127 KANN 1, file 0600), the night run
(dry run counts, real run calls the sender) and BBS._hk_return (no return while a way exists, the PN it sends).
Invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)

import os
import shutil
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_hk_return as ret, bbs_hk_run as hkrun, bbs_housekeeping as hk
from test_bbs_hk_run_a7 import NOW, FakeDB, row

ON = dict(hk.HK_DEFAULTS, hk_noroute_return_days=5)
local = lambda r: False         # noqa: E731


class TestDue(unittest.TestCase):
    def mail(self, **kw):
        return hkrun.mail_of(row(1, 6, **kw), local)

    def test_due_and_not(self):
        self.assertTrue(hk.noroute_due(self.mail(), ON, NOW))
        self.assertFalse(hk.noroute_due(self.mail(), dict(ON, hk_noroute_return_days=0), NOW))     # off
        self.assertFalse(hk.noroute_due(hkrun.mail_of(row(1, 4), local), ON, NOW))                 # too young
        for kw in (dict(typ='B'), dict(q_rows=1), dict(open_q=True), dict(marked=True), dict(flag='H'),
                   dict(flag='X'), dict(subject='Undelivered mail in MD5BBS')):
            with self.subTest(kw):
                self.assertFalse(hk.noroute_due(self.mail(**kw), ON, NOW))
        self.assertFalse(hk.noroute_due(hkrun.mail_of(row(1, 9), lambda r: True), ON, NOW))      # local user


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.t = [1767000000.0]

    def returns(self):
        return ret.Returns(self.dir, clock=lambda: self.t[0])

    def test_once_per_bid_and_day_limit(self):
        r = self.returns()
        self.assertTrue(r.may('B1MD1BBS', 2))
        r.note('B1MD1BBS')
        self.assertFalse(self.returns().may('B1MD1BBS', 2))            # over a restart
        r = self.returns()
        r.note('B2MD1BBS')
        self.assertFalse(r.may('B3MD1BBS', 2))                          # 2 today
        self.t[0] += 86400
        self.assertTrue(self.returns().may('B3MD1BBS', 2))              # next UTC day
        self.assertFalse(self.returns().may('B1MD1BBS', 2))             # the BID still remembered
        self.assertFalse(r.may('B9MD1BBS', 0))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, ret.FILE)).st_mode), 0o600)

    def test_bad_file(self):
        with open(os.path.join(self.dir, ret.FILE), 'w') as f:
            f.write('{"bids": {"B1MD1BBS": "x"}, "n": -3, "day": 5}')
        r = self.returns()
        self.assertTrue(r.may('B1MD1BBS', 1))


class TestRun(unittest.TestCase):
    def rows(self):
        return [row(1, 6), row(2, 6, q_rows=1), row(3, 2)]

    def test_dry_counts_real_sends(self):
        sent = []
        dry = hkrun.run(FakeDB(self.rows()), dict(ON), NOW, local, '', noroute=lambda r: sent.append(r) or True)
        self.assertEqual((dry['returned'], sent), (1, []))
        rep = hkrun.run(FakeDB(self.rows()), dict(ON, hk_dry_run=False), NOW, local, '',
                        noroute=lambda r: sent.append(r['msgid']) or True)
        self.assertEqual((rep['returned'], sent), (1, [1]))
        rep = hkrun.run(FakeDB(self.rows()), dict(ON, hk_dry_run=False), NOW, local, '', noroute=lambda r: False)
        self.assertEqual(rep['returned'], 0)                            # memory / limit said no
        rep = hkrun.run(FakeDB(self.rows()), dict(ON, hk_dry_run=False), NOW, local, '')
        self.assertEqual(rep['returned'], 0)                            # no sender: nothing


class TestBBSReturn(unittest.TestCase):
    def setUp(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, True)
        self.data = os.path.join(base, 'data')
        os.mkdir(self.data)
        self.sent = []
        mail = dict(typ='P', bid='B1MD1BBS', to_call='MD3XYZ', to_bbs='MD9BBS.#TST.DEU.EU', from_call='MD1ABC',
                    from_bbs='MD1BBS', subject='hello', header=b'R:261220/1200z @:MD4BBS.#TST.DEU.EU\r',
                    msg=b'line 1\rline 2\r')
        self.way = ''
        self.bbs = SimpleNamespace(
            _pms_cfg={'user': 'MD2BBS', 'bbs_hk_cfg': {'hk_noroute_return_days': 5}}, _own_bbs_address='MD2BBS.#TST',
            _logTag='T: ', get_trash_msg_fm_BID=lambda mid, tag='IN': dict(mail),
            _get_fwd_bbs_pn=lambda msg, trace=None: self.way,
            new_own_msg=lambda m, kind, enc: self.sent.append(m) or 77,
            add_local_msg_to_fwd_by_id=lambda mid: None)

    def call(self):
        from bbs.bbs_main import BBS
        self.bbs._hk_return = lambda r, m: BBS._hk_return(self.bbs, r, m)
        with mock.patch('cfg.constant.CFG_data_path', self.data):
            return BBS._hk_returner(self.bbs)(dict(msgid=1, bid='B1MD1BBS'))

    def test_memory_not_writable_sends_nothing(self):
        """ SECURITY>BBS-130 SOLL 1: _save fails -> 0 sent, the rest of the night stops; next night again 0 """
        from bbs.bbs_main import BBS
        self.bbs._hk_return = lambda r, m: BBS._hk_return(self.bbs, r, m)
        with mock.patch('cfg.constant.CFG_data_path', self.data), \
                mock.patch.object(ret.Returns, '_save', side_effect=OSError('full')), \
                self.assertLogs('BBS', 'WARNING'):
            noroute = BBS._hk_returner(self.bbs)
            self.assertFalse(noroute(dict(msgid=1, bid='B1MD1BBS')))
            self.assertFalse(noroute(dict(msgid=1, bid='B1MD1BBS')))
            self.assertFalse(BBS._hk_returner(self.bbs)(dict(msgid=1, bid='B1MD1BBS')))
        self.assertEqual(self.sent, [])

    def test_send_fails_bid_stays_used(self):
        self.bbs.new_own_msg = lambda m, kind, enc: None
        self.assertFalse(self.call())
        self.bbs.new_own_msg = lambda m, kind, enc: self.sent.append(m) or 77
        self.assertFalse(self.call())
        self.assertEqual(self.sent, [])

    def test_reason_target_cut(self):
        mail = self.bbs.get_trash_msg_fm_BID(1)
        mail['to_bbs'] = 'MD9BBS.' + 'X' * 80 + '\x1b[2J'
        self.bbs.get_trash_msg_fm_BID = lambda mid, tag='IN': dict(mail)
        self.assertTrue(self.call())
        reason = self.sent[0]['msg'].split(b'\r')[1]
        self.assertNotIn(b'\x1b', reason)
        self.assertNotIn(b'X' * 34, reason)

    def test_sends_once(self):
        self.assertTrue(self.call())
        out = self.sent[0]
        self.assertEqual((out['receiver'], out['recipient_bbs'], out['sender']),
                         ('MD1ABC', 'MD4BBS.#TST.DEU.EU', 'MD2BBS'))
        self.assertTrue(out['subject'].startswith('Undelivered mail in MD2BBS'))
        self.assertIn(b'SP MD3XYZ @ MD9BBS.#TST.DEU.EU < MD1ABC', out['msg'])
        self.assertFalse(self.call())                                   # once per BID
        self.assertEqual(len(self.sent), 1)

    def test_no_return_while_a_way_exists(self):
        self.way = 'MD5BBS'
        self.assertFalse(self.call())
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
