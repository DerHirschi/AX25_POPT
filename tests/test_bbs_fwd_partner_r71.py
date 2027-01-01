"""PRIO 101 c (KOORDINATION, R71): the forward window's tab 'Partner' (formerly 'Routes') - the routes are in the
route audit, the tab shows the partner values: BBS.fwd_partner_info (speed, sessions/aborts, down since, last good
session, PN spreading, BL group; memory and config only), the snapshot bbs.fwd_q_state carries them as plain
values (partners[call].info), the window writes them in its fifth column ('–' where nothing is known), the button
'Show routes in the audit'. Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus
from fnc.str_fnc import get_strTab
from tests.display_ok import display_ok


def bbs_with(fwd_cfg, pms_cfg=None, status=None):
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'test> '
    bbs._fwd_cfg = fwd_cfg
    bbs._pms_cfg = pms_cfg or {}
    bbs._status = status if status is not None else BBSStatus()
    return bbs


class Info(unittest.TestCase):
    def test_values_of_the_partners(self):
        status = BBSStatus()
        status.session_end('MD2BBS', started=1000.0, now=1010.0, rx=5000, tx=5000)
        status.note_error('MD3BBS', 'no connect', now=2000.0)
        bbs = bbs_with({'MD2BBS': {'fwd_balance_pn': True}, 'MD3BBS': {'fwd_balance_pn': 'yes'}, 'MD4BBS': {}},
                       status=status)
        info = bbs.fwd_partner_info()
        self.assertEqual(sorted(info), ['MD2BBS', 'MD3BBS'])          # an empty entry is no partner
        self.assertIsNotNone(info['MD2BBS']['bps'])
        self.assertEqual((info['MD2BBS']['balance_pn'], info['MD3BBS']['balance_pn']), (True, False))
        self.assertEqual(info['MD3BBS']['fail_since'], 2000.0)
        self.assertIsNone(info['MD3BBS']['last_good'])
        self.assertEqual(info['MD2BBS']['bl_group'], '')

    def test_bl_group_and_broken_groups(self):
        from bbs import bbs_bl_group as grp
        cfg = {'MD2BBS': {grp.GROUP_KEY: 'NORD'}, 'MD3BBS': {grp.GROUP_KEY: 'NORD'}}
        bbs = bbs_with(cfg)
        with mock.patch.object(grp, 'groups', return_value={'NORD': ['MD2BBS', 'MD3BBS']}):
            self.assertEqual(bbs.fwd_partner_info()['MD3BBS']['bl_group'], 'NORD')
        from cfg.logger_config import BBS_LOG
        with mock.patch.object(grp, 'groups', side_effect=ValueError('bad')), \
                self.assertLogs(BBS_LOG, level='WARNING'):
            self.assertEqual(bbs.fwd_partner_info()['MD3BBS']['bl_group'], '')


class Snapshot(unittest.TestCase):
    def core_of(self, bbs):
        return SimpleNamespace(bbs=bbs)

    def snap(self, info):
        from bbs import bbs_ui_port as port
        bbs = mock.MagicMock()
        bbs.get_fwdPort_vars.return_value = {}
        bbs.get_bbsQ_vars.return_value = {'MD2BBS': {}}
        bbs.get_fwdCfg.return_value = {'port_id': 1}
        if isinstance(info, Exception):
            bbs.fwd_partner_info.side_effect = info
        else:
            bbs.fwd_partner_info.return_value = info
        with mock.patch.object(port, '_bbs', return_value=bbs):     # TW-P147-3: the counters of one partner
            return {'partners': {'MD2BBS': port._fwd_q_partner(None, 'MD2BBS', view='counters')['partner']}}

    def test_plain_values(self):
        out = self.snap({'MD2BBS': {'bps': 120, 'measured': 3, 'runs': 4, 'aborts': 1, 'fail_since': None,
                                    'last_good': 1.8e9, 'balance_pn': 'yes', 'bl_group': 'X' * 50,
                                    'secret': 'never'}})
        self.assertEqual(out['partners']['MD2BBS']['info'],
                         {'bps': 120, 'measured': 3, 'runs': 4, 'aborts': 1, 'fail_since': None, 'last_good': 1.8e9,
                          'balance_pn': False, 'bl_group': 'X' * 20})

    def test_failure_gives_no_values(self):
        from cfg.logger_config import logger
        with self.assertLogs(logger, level='WARNING'):
            out = self.snap(RuntimeError('db'))
        self.assertEqual(out['partners']['MD2BBS']['info'], {})


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_tab_and_values(self):
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.guiBBS_fwd_q import NO_VALUE
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        state = {'ports': {1: {'block_timer': 0, 'block_byte_c': 0, 'block_tasks': 0}}, 'partners': {'MD2BBS': 1}}
        counters = {'port_id': 1, 'queue_n': 0, 'next_n': 0, 'statistic': {},       # TW-P147-3: bbs.fwd_q_partner
                    'info': {'bps': 120, 'runs': 4, 'aborts': 1, 'fail_since': None, 'last_good': 1.8e9,
                             'balance_pn': True, 'bl_group': ''}}

        def query(_w, name, **args):
            if name == 'bbs.fwd_q_partner' and args.get('view') == 'counters':
                return {'call': args['call'], 'view': 'counters', 'partner': counters}
            return {'rows': [], 'more': False}
        root_win = mock.MagicMock(main_win=self.root, style=None)
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0), \
                mock.patch('tests.bbs_fwdq_window.FwdQWindow.tasker', lambda _self: None), \
                mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: False), \
                mock.patch('gui.bbs_gui.guiBBS_fwd_q.ui_access.snapshot', lambda _w, _k: state), \
                mock.patch('gui.bbs_gui.bbs_async_snap.ui_access.core_query', query):
            win = BBS_fwd_Q(root_win)
            self.addCleanup(win.destroy)
            self.assertEqual(win._tabctl.tab(1, 'text'), get_strTab('bbs_fwdw_partner', 0))
            win.select_partner('MD2BBS')
            v = {k: win._route_vars[k].get() for k in ('speed', 'runs', 'fail_since', 'last_good', 'balance',
                                                       'bl_group')}
        self.assertEqual(v['speed'], get_strTab('bbs_fwdw_speed', 0).format('120 B/s'))
        self.assertEqual(v['runs'], get_strTab('bbs_fwdw_runs', 0).format(4, 1))
        self.assertEqual(v['fail_since'], get_strTab('bbs_fwdw_fail_since', 0).format(NO_VALUE))
        self.assertNotIn(NO_VALUE, v['last_good'])
        self.assertEqual(v['balance'], get_strTab('bbs_fwdw_balance', 0).format(get_strTab('bbs_fwdw_on', 0)))
        self.assertEqual(v['bl_group'], get_strTab('bbs_fwdw_bl_group', 0).format(NO_VALUE))

    def test_button_text(self):
        self.assertEqual(get_strTab('bbs_fwdw_audit', 0), 'Routen im Audit zeigen')


if __name__ == '__main__':
    unittest.main()
