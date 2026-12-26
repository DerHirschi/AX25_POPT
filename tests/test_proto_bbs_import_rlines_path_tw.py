"""
BBS-151 (bbs_forward.md 3.15, "Path check"), on R67: the R: lines moved from an imported mail into the header
are its path - a forward partner named in them does not get the mail (3.8 step 4, as for a received mail); a
partner not in them does; a block beyond the limits (left in the text) does not count for the path.
Independent tests of DEV-Testwache: the real import step (bbs_main._mail_import_task with the real
take_mail_import) gives the stored row, the real add_local_msg_to_fwd_by_id with the real bulletin lookup takes
it; only the DB is a stand-in. Calls MD<n>xxx, own box MD4BBS, partners MD1BBS / MD2BBS.
"""
import cli  # noqa: F401  (import order)
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp
from bbs import bbs_main

TS = 'R:261226/{h:02d}00Z @:{c}.#HH.DEU.EU #:{n} $:{n}_{c}'


def rl(call, n=1):
    return TS.format(h=n % 24, c=call, n=n)


def mail(lines, head='SB ALL @ WW < MD5USR', subject='Rundspruch'):
    return b''.join((x if isinstance(x, bytes) else x.encode()) + b'\r' for x in [head, subject] + list(lines) +
                    ['/EX'])


class _DB:
    def __init__(self):
        self.rows, self.fwd, self.fm = {}, [], []

    def bbs_get_msg_fm_outTab_by_mid(self, mid):
        return dict(self.rows[mid])

    def bbs_get_in_marks(self, bid):
        return []

    def bbs_insert_msg_fm_fwd(self, msg_struc):
        self.fm.append(dict(msg_struc))
        return True

    def bbs_insert_msg_to_fwd(self, msg):
        self.fwd.append(msg['fwd_bbs_call'])
        return True


class Path(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = os.path.join(tmp.name, 'import.poxt')
        db = self.db = _DB()
        b = self.bbs = bbs_main.BBS.__new__(bbs_main.BBS)
        b._logTag = 'T '
        b._pms_cfg = {'user': 'MD4BBS', 'regio': '#HH.DEU.EU'}
        b._own_bbs_address = 'MD4BBS.#HH.DEU.EU'
        b._new_own_bid = lambda mid: f'{mid}_MD4BBS'
        b._db = db
        b._fwd_cfg = {'MD1BBS': {'bl_fwd': True}, 'MD2BBS': {'bl_fwd': True}}
        b.is_bid_in_db = lambda bid: bbs_main.FWD_RESP_OK
        b.note_rx_bid = lambda bid, mid: None

        def new_own_msg(m, *a, **k):
            mid = len(db.rows) + 100
            db.rows[mid] = dict(m, mid=mid, path=m.get('path', ''))
            return mid
        b.new_own_msg = new_own_msg
        b._mail_import_report = lambda *a: None
        b._note_import = lambda *a: None
        b.send_sysop_msg = lambda *a, **k: None
        for name, fn in (('_is_fwd_local', lambda self, msg: False), ('_check_cc_tab', lambda self, msg: None),
                         ('_build_new_fwd_Q', lambda self: None), ('_global_block_list', lambda self, *k: []),
                         ('_check_redir_hbbs', lambda self, msg: msg)):
            p = mock.patch.object(bbs_main.BBS, name, fn)
            p.start()
            self.addCleanup(p.stop)
        real = imp.take_mail_import
        p = mock.patch.object(bbs_main, 'take_mail_import', lambda store, *a, **k: real(store, self.file))
        p.start()
        self.addCleanup(p.stop)

    def forward(self, lines, routed=True):
        with open(self.file, 'wb') as f:
            f.write(mail(lines))
        self.bbs._mail_import_task()
        (mid,) = self.db.rows
        self.assertEqual(self.bbs.add_local_msg_to_fwd_by_id(mid), routed)
        return sorted(self.db.fwd), self.db.rows[mid]

    def test_partner_in_moved_lines_left_out(self):
        got, row = self.forward([rl('MD3BBS', 2), rl('MD1BBS', 1), '', 'Text'])
        self.assertTrue(row.get('header'), 'the R: lines were moved (precondition)')
        self.assertEqual(got, ['MD2BBS'], 'MD1BBS is on the R: path')

    def test_lowest_line_partner_left_out_too(self):
        got, _ = self.forward([rl('MD1BBS', 2), rl('MD2BBS', 1), '', 'Text'], routed=False)
        self.assertEqual(got, [], 'both partners on the path: no forward (no route)')

    def test_partner_not_in_lines_gets_it(self):
        got, row = self.forward([rl('MD3BBS', 2), rl('MD5BBS', 1), '', 'Text'])
        self.assertTrue(row.get('header'))
        self.assertEqual(got, ['MD1BBS', 'MD2BBS'])

    def test_block_beyond_limits_does_not_count(self):
        for what, lines in (('51 lines', [rl('MD1BBS', i) for i in range(51)]),
                            ('256 characters', [rl('MD1BBS') + ' ' + 'x' * 250]),
                            ('non-ASCII', [rl('MD1BBS') + ' [Lüneburg]'])):
            with self.subTest(what):
                self.setUp()
                got, row = self.forward(lines + ['', 'Text'])
                self.assertFalse(row.get('header'), 'left in the text (precondition)')
                self.assertEqual(got, ['MD1BBS', 'MD2BBS'], 'R: lines left in the text are no path')

    def test_counter_no_r_lines(self):
        got, _ = self.forward(['Text'])
        self.assertEqual(got, ['MD1BBS', 'MD2BBS'])


if __name__ == '__main__':
    unittest.main()
