"""
Quick switch 'FWD active' (DEV-GUI side frame, GUI>BBS-25/26, user decision 22.12.: saved, hint in the box
status): BBS.set_fwd_enabled / is_fwd_enabled. Own key fwd_paused, enable_fwd (PMS mode) stays untouched.
Bare BBS (object.__new__) and a stand-in for POPT_CFG; invented calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_status
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg
from test_bbs_apply_cfg import FakeCfg, bare_bbs
from test_bbs_status import FakeBBS


class Sess:
    def __init__(self, call, tx=True):
        self.call, self._tx, self.stops = call, tx, 0

    def request_stop(self):
        self.stops += 1

    def get_dest_bbs_call(self):
        return self.call

    def get_port_id(self):
        return 1


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg()
        for target in ('bbs.bbs_main.POPT_CFG',):
            p = mock.patch(target, self.cfg)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('bbs.bbs_main.BBS_LOG')
        p.start()
        self.addCleanup(p.stop)
        self.box = bare_bbs()
        self.box._pms_cfg = self.cfg.get_BBS_cfg()
        self.box._fwd_stop = {}


class TestSwitch(Base):

    def test_default_on(self):
        self.assertTrue(self.box.is_fwd_enabled())
        self.assertFalse(getNew_BBS_cfg().get('fwd_paused', False))

    def test_off_saves_stops_sessions_keeps_pms_mode(self):
        out, inc = Sess('MD2BBS'), Sess('MD3BBS', tx=False)
        self.box._fwd_connections = [out, inc]
        self.assertTrue(self.box.set_fwd_enabled(False))
        self.assertFalse(self.box.is_fwd_enabled())
        self.assertTrue(self.cfg.live['fwd_paused'])
        self.assertTrue(self.cfg.live['enable_fwd'])                # PMS mode untouched
        self.assertEqual(self.cfg.saves, 1)
        self.assertEqual((out.stops, inc.stops), (1, 1))            # like stop_fwd: FQ on their next turn
        self.assertFalse(self.box._pms_cfg_hasChanged)              # no reinit
        self.assertFalse(self.box.is_fwd_stopping(1))               # no port stop: on again works at once

    def test_on_again(self):
        self.box.set_fwd_enabled(False)
        self.assertTrue(self.box.set_fwd_enabled(True))
        self.assertTrue(self.box.is_fwd_enabled())
        self.assertFalse(self.cfg.live['fwd_paused'])
        self.assertEqual(self.cfg.saves, 2)

    def test_same_state_saves_nothing(self):
        self.assertFalse(self.box.set_fwd_enabled(True))
        self.assertEqual(self.cfg.saves, 0)


class TestGates(Base):

    def test_no_new_outgoing_session_while_paused(self):
        self.box._fwd_stop = {}
        self.box._fwd_ports = {1: {}}
        self.box.set_fwd_enabled(False)
        with mock.patch('bbs.bbs_main.BBSConnection') as conn_cls:
            link = SimpleNamespace(port_id=1, cli=SimpleNamespace(stat_identifier=object()))
            self.assertIsNone(self.box.init_tx_fwd(link))
            self.assertIsNone(self.box.init_rev_fwd_conn(link))
            conn_cls.assert_not_called()
        self.box._fwd_ports = mock.MagicMock()
        self.box._fwd_ports.items.side_effect = AssertionError('no port loop while paused')
        self.box._exec_fwdQ_task()                                  # returns before the port loop

    def test_outgoing_again_after_on(self):
        self.box._fwd_stop = {}
        self.box._update_fwd_alarm = lambda: None
        self.box.set_fwd_enabled(False)
        self.box.set_fwd_enabled(True)
        with mock.patch('bbs.bbs_main.BBSConnection') as conn_cls:
            conn_cls.return_value.e = False
            self.assertIs(self.box.init_tx_fwd(SimpleNamespace(port_id=1)), conn_cls.return_value)


class TestStatus(unittest.TestCase):

    def test_box_status_says_paused(self):
        bbs = FakeBBS()
        bbs.pms['fwd_paused'] = True
        snap = bbs_status.BBSStatus().snapshot(bbs, now=1_800_000_000.0)
        self.assertFalse(snap['fwd_on'])
        self.assertTrue(snap['fwd_paused'])
        self.assertIn('FWD off (paused)', bbs_status.format_cli(snap))
        bbs.pms['fwd_paused'] = False
        snap = bbs_status.BBSStatus().snapshot(bbs, now=1_800_000_000.0)
        self.assertTrue(snap['fwd_on'])
        self.assertNotIn('paused', bbs_status.format_cli(snap))


if __name__ == '__main__':
    unittest.main()
