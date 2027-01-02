"""
R83-1 B9 (user live 02.01., class A): NETX 'send now' built its service mails and queued them (pms_fwd_q flag '$',
taken into the forward queue in memory), but the next forward session - we called or the partner called - never
offered them, on both boxes; mails built during a session went. Cause: a BBS settings change runs _reinit, which
builds new, empty forward queues in memory; the DB rows stayed '$' (and 'SW'), and the queue build loads only
'F' / 'S='. So every mail loaded before a settings change waited until the next restart (which releases them).
Now _reinit releases them like the start does and builds the queue again.
Real BBS queue code on an in-memory DB (tests/db_fixtures), partner MD3BBS; invented calls.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS
from db_fixtures import DEST_BBS, make_memory_db

CFG = {'bin_mode': False, 'user': 'MD1BBS', 'enable_fwd': True,
       'fwd_bbs_cfg': {DEST_BBS: {'dest_call': DEST_BBS, 'port_id': 0}}}


class TestReinitKeepsQueue(unittest.TestCase):

    def setUp(self):
        p = mock.patch.object(bbs_main, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)
        self.db = make_memory_db()
        self.conn = self.db.db.conn
        b = self.box = object.__new__(BBS)
        b._logTag = 'T: '
        b._db = self.db
        b._pms_cfg = dict(CFG)
        b._fwd_cfg = dict(CFG['fwd_bbs_cfg'])
        b._fwd_connections = {}
        b.send_sysop_msg = mock.Mock()
        b._add_tasker_q = mock.Mock()
        b._build_fwd_BBSq_vars()

    def flags(self):
        return dict(self.conn.execute('SELECT BID, flag FROM pms_fwd_q').fetchall())

    def queued(self):
        return sorted(self.box._fwd_BBS_q[DEST_BBS]['bbs_fwd_q'])

    def reinit(self):
        b = self.box
        names = ('_save_bbs_statistic', '_del_all_pms_fwd_schedule', '_fix_dead_conn_timeouts', '_set_pms_home_bbs',
                 '_reinit_stationID_pmsFlag', '_set_pms_fwd_schedule', '_build_fwd_port_vars',
                 '_reinit_scheduled_tasks')
        with mock.patch.multiple(b, **{n: mock.DEFAULT for n in names}), \
                mock.patch.object(bbs_main.POPT_CFG, 'get_BBS_cfg', return_value=dict(CFG)), \
                mock.patch.object(bbs_main, 'prime_hosts'):
            self.assertTrue(b._reinit())

    def test_loaded_mails_come_back_after_a_settings_change(self):
        self.box._build_new_fwd_Q_task()
        self.assertEqual((self.queued(), self.flags()), (['O1', 'O2'], {'O1': '$', 'O2': '$'}))
        self.reinit()                                                  # e.g. the sysop saved the BBS settings
        self.assertEqual(self.flags(), {'O1': 'F', 'O2': 'F'})
        self.box._add_tasker_q.assert_any_call('_build_new_fwd_Q')
        self.box._build_new_fwd_Q_task()
        self.assertEqual(self.queued(), ['O1', 'O2'])                  # offered in the next session again
        self.assertTrue(all(m['flag'] == 'F' for m in self.box._fwd_BBS_q[DEST_BBS]['bbs_fwd_q'].values()))

    def test_later_answers_released_too(self):
        self.box._build_new_fwd_Q_task()
        self.db.bbs_outMsg_wait_by_FWD_ID('O1-' + DEST_BBS)          # the partner said '=' for O1
        self.reinit()
        self.assertEqual(self.flags(), {'O1': 'S=', 'O2': 'F'})
        self.box._build_new_fwd_Q_task()
        self.assertEqual(self.queued(), ['O1', 'O2'])

    def test_no_release_while_a_session_runs(self):
        self.box._build_new_fwd_Q_task()
        self.box._fwd_connections = {'x': object()}
        self.assertFalse(self.box._reinit())
        self.assertEqual(self.flags(), {'O1': '$', 'O2': '$'})
        self.assertEqual(self.queued(), ['O1', 'O2'])


if __name__ == '__main__':
    unittest.main()
