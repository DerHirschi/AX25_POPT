""" PRIO 53 DX mode, BBS part (SKIZZE_DXMODUS E3/E4):
E3 set_port_quiet_query: the MAIL beacon is skipped on a quiet port in its rhythm, the timer runs on, nothing
   is caught up; other ports send. E4 stop_fwd(port, until_resume=True) holds until resume_fwd(port).
Invented calls only. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest.mock import MagicMock, patch

from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg


def pn(bid, to_call):
    return (1, bid, 'MD5ABC', 'MD5BBS', to_call, 'MD1BBS.#TST.DEU.EU', 'Subj', '261221/1100', 1, 'IN')


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = patch('bbs.bbs_main.POPT_CFG.get_port_CFG_fm_id', return_value={'parm_PacLen': 256})
        p.start()
        self.addCleanup(p.stop)
        b = self.bbs = BBS.__new__(BBS)
        b._logTag = 'BBS-Test: '
        b._pms_cfg = dict(getNew_BBS_cfg(), user='MD1BBS', regio='#TST.DEU.EU', sysop='MD2SYS')
        b._pms_cfg['mail_beacon'] = {1: {'enabled': True, 'text': '%10\nMail for:$Q\n'},
                                     2: {'enabled': True, 'text': '%10\nMail for:$Q\n'}}
        b._db = MagicMock()
        b._db.bbs_get_pn_msg_Tab_for_GUI.return_value = [pn('B1', 'MD3USR')]
        b._db.bbs_get_pn_msg_Tab_for_PMS.return_value = [(b'B1', 'MD5ABC', 'MD5BBS', 'MD3USR', '', 'S',
                                                          b'2099-01-01 00:00:00', 1, 'IN', '')]
        b._db.bbs_get_bl_msg_Tab_for_GUI.return_value = [()] * 5
        b._port_handler = MagicMock()
        b._fwd_stop = {}
        b._fwd_connections = []
        self.sent = []
        b._port_handler.api.send_UI.side_effect = lambda conf: self.sent.append(conf['port_id']) or True


class TestE3QuietBeacon(Base):
    def test_without_query_as_today(self):
        self.bbs._mail_beacon_task(now=0)
        self.bbs._mail_beacon_task(now=600)
        self.assertEqual(sorted(self.sent), [1, 2])
        self.assertFalse(self.bbs.is_port_quiet(1))

    def test_quiet_port_skipped_in_rhythm_no_catch_up(self):
        quiet = {1}
        self.bbs.set_port_quiet_query(lambda port_id: port_id in quiet)
        self.bbs._mail_beacon_task(now=0)
        self.bbs._mail_beacon_task(now=600)
        self.assertEqual(self.sent, [2])                     # port 1 quiet, port 2 sends
        quiet.clear()                                        # DX mode ends
        self.bbs._mail_beacon_task(now=602)
        self.assertEqual(self.sent, [2])                     # no catch-up right after the end
        self.bbs._mail_beacon_task(now=1200)
        self.assertEqual(sorted(self.sent), [1, 2, 2])       # next one in the old rhythm

    def test_broken_query_does_not_stop_the_beacon(self):
        self.bbs.set_port_quiet_query(lambda port_id: 1 / 0)
        self.bbs._mail_beacon_task(now=0)
        self.bbs._mail_beacon_task(now=600)
        self.assertEqual(sorted(self.sent), [1, 2])

    def test_query_removed(self):
        self.bbs.set_port_quiet_query(lambda port_id: True)
        self.assertTrue(self.bbs.is_port_quiet(1))
        self.bbs.set_port_quiet_query(None)
        self.assertFalse(self.bbs.is_port_quiet(1))


class TestE4StopUntilResume(Base):
    def test_holds_until_resume(self):
        b = self.bbs
        conn = MagicMock()
        conn.get_port_id.return_value = 1
        b._fwd_connections = [conn]
        self.assertEqual(b.stop_fwd(1, until_resume=True), 1)
        conn.request_stop.assert_called_once()
        with patch('bbs.bbs_main.time.time', return_value=10 ** 12):     # long after any deadline
            self.assertTrue(b.is_fwd_stopping(1))
        self.assertFalse(b.is_fwd_stopping(2))
        self.assertIsNone(b.init_tx_fwd(MagicMock(port_id=1)))
        self.assertTrue(b.resume_fwd(1))
        self.assertFalse(b.is_fwd_stopping(1))
        self.assertFalse(b.resume_fwd(1))

    def test_expiring_stop_does_not_shorten_a_held_one(self):
        b = self.bbs
        b.stop_fwd(1, until_resume=True)
        b.stop_fwd(1)                                        # e.g. a J3 port stop meanwhile
        with patch('bbs.bbs_main.time.time', return_value=10 ** 12):
            self.assertTrue(b.is_fwd_stopping(1))

    def test_without_until_resume_as_today(self):
        b = self.bbs
        b.stop_fwd(1)
        self.assertTrue(b.is_fwd_stopping(1))
        with patch('bbs.bbs_main.time.time', return_value=10 ** 12):
            self.assertFalse(b.is_fwd_stopping(1))

    def test_resume_never_lifts_the_exit_stop(self):
        b = self.bbs
        b.stop_fwd(None)
        self.assertFalse(b.resume_fwd(None))
        b.stop_fwd(1, until_resume=True)
        self.assertTrue(b.resume_fwd(1))
        self.assertTrue(b.is_fwd_stopping(1))                # PoPT exit still stops all ports


if __name__ == '__main__':
    unittest.main()
