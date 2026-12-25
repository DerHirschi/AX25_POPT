""" R63 (Fern-GUI S2 of gui/UserDB): what the User-DB window, its connection history tab and the overview read
from the APRS config and the MH, through the facade only - userdb.own_position (lat/lon only, never the rest of the
APRS area), userdb.state.peer_params_learning, userdb.conn_history (slow; base call normalized, rows / fields /
texts bounded) and userdb.symbols; all operator, local only. The three GUI files hold no POPT_CFG read and no live
MH / AIS object any more (arch ratchet). Calls invented (MD<n>xxx). """
import ast
import os
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports, as the Testwache tests)
import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* area
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from core.ui_port import LocalClient, QUERIES, QueryRefused
from core.ui_port.client import NetSession
from test_ui_port_s2_facade import fake_core

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES = ('userdb.own_position', 'userdb.conn_history', 'userdb.symbols')
SECRET = 'Geheim-APRS-4711'


def _hist(call, n=1, **extra):
    t0 = datetime(2026, 1, 2, 3, 4, 5)
    rows = []
    for i in range(n):
        ent = dict(from_call=call, own_call='MD9OWN', port_id=1, typ='AX25', image_typ='ax25', via=['MD5DIG'],
                   ch_id=2, disco=True, duration=timedelta(seconds=65), tx_bytes_n=1234, rx_bytes_n=5,
                   tx_pack_n=3, rx_pack_n=4, time=t0 + timedelta(minutes=i))
        ent.update(extra)
        rows.append(ent)
    return rows


class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, kind, fields):
        self.got.append((kind, fields))


class FacadeR63(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.core = fake_core()
        self.db = UserDB()
        self.core.get_userDB = lambda: self.db
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.op = LocalClient(self.core, role='operator')
        self.viewer = LocalClient(self.core, role='viewer')
        self.rec = Rec()
        for c in (self.admin, self.op):
            c.subscribe(self.rec, kinds={'job_done'})
        self.mh = mock.Mock(spec=['get_conn_hist_by_call', 'get_conn_hist'])
        self.mh.get_conn_hist_by_call.return_value = []
        self.core.get_mh = lambda: self.mh

    def slow(self, client, **args):
        job = client.query('userdb.conn_history', **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done' and f.get('id') == job]
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail('no job_done')

    # -- roles, local only
    def test_roles_local_only(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True))
        self.assertTrue(QUERIES['userdb.conn_history'].slow)
        self.assertFalse(QUERIES['userdb.symbols'].slow or QUERIES['userdb.own_position'].slow)
        from test_ui_port_s2_security import NET_QUERIES
        self.assertFalse(set(NAMES) & set(NET_QUERIES))
        for name in NAMES:
            with self.assertRaises(QueryRefused):
                self.viewer.query(name, **({'call': 'MD1ABC'} if name == 'userdb.conn_history' else
                                           {'calls': ['MD1ABC']} if name == 'userdb.symbols' else {}))

    def test_net_session_refused(self):
        self.assertTrue(all(QUERIES[n].local_only for n in NAMES))
        self.assertTrue(hasattr(NetSession, '__init__'))        # a NetSession refuses local_only names (s2_security)

    # -- own position
    def test_own_position_only_lat_lon(self):
        cfg = {'ais_lat': 51.5, 'ais_lon': '7.25', 'ais_pass': SECRET, 'ais_call': 'MD1OWN', 'ais_host': ('h', 1)}
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_aprs_ais', return_value=cfg):
            got = self.op.query('userdb.own_position')
        self.assertEqual(got, {'lat': 51.5, 'lon': 7.25})
        self.assertNotIn(SECRET, repr(got))
        for bad in ({}, {'ais_lat': 'x', 'ais_lon': None}, {'ais_lat': float('nan'), 'ais_lon': 1e9}, None):
            with self.subTest(bad), mock.patch('cfg.popt_config.POPT_CFG.get_CFG_aprs_ais', return_value=bad):
                self.assertEqual(self.op.query('userdb.own_position'), {'lat': 0.0, 'lon': 0.0})

    # -- state
    def test_state_peer_params_learning(self):
        for cfg, want in (({'peer_params': False}, False), ({'peer_params': True}, True), ({}, True), (None, True)):
            with self.subTest(cfg), mock.patch('cfg.popt_config.POPT_CFG.get_db_maint_cfg', return_value=cfg):
                got = self.viewer.query('userdb.state')
            self.assertEqual(got, {'save_blocked': False, 'peer_params_learning': want})

    # -- connection history
    def test_conn_history_plain_rows(self):
        self.mh.get_conn_hist_by_call.return_value = _hist('MD1ABC-7', 2) + _hist('MD2XYZ')
        done = self.slow(self.op, call=' md1abc-7 ')
        self.assertTrue(done['ok'], done)
        self.mh.get_conn_hist_by_call.assert_called_once_with('MD1ABC')     # normalized base call
        self.assertFalse(done['result']['more'])
        rows = done['result']['rows']
        self.assertEqual(len(rows), 2)                                       # the other call is left out
        from UserDB.userdb_fields import CONN_HIST_FIELDS
        self.assertEqual(tuple(rows[0]), CONN_HIST_FIELDS)
        self.assertEqual(rows[0]['own_call'], 'MD9OWN')
        self.assertEqual(rows[0]['via'], ['MD5DIG'])
        self.assertEqual(rows[0]['tx_bytes_n'], 1234)
        self.assertTrue(rows[0]['duration'] and rows[0]['time'])
        self.assertNotIn('from_call', rows[0])

    def test_conn_history_open_connection(self):
        self.mh.get_conn_hist_by_call.return_value = _hist('MD1ABC', disco=False, time=None)
        row = self.slow(self.op, call='MD1ABC')['result']['rows'][0]
        self.assertEqual((row['duration'], row['time']), ('', ''))

    def test_conn_history_bounds(self):
        from UserDB.userdb_fields import CONN_HIST_ROWS_MAX, CONN_HIST_TEXT_MAX, CONN_HIST_VIA_MAX
        long = 'X' * 500 + '\x1b[2J'
        self.mh.get_conn_hist_by_call.return_value = (
            _hist('MD1ABC', CONN_HIST_ROWS_MAX + 5, own_call=long, typ=long, via=[long] * 50, ch_id='nan')
            + ['kein dict', None])
        done = self.slow(self.op, call='MD1ABC')
        self.assertTrue(done['ok'], done)
        self.assertTrue(done['result']['more'])
        rows = done['result']['rows']
        self.assertEqual(len(rows), CONN_HIST_ROWS_MAX)
        from fnc.str_fnc import conv_time_DE_str
        self.assertEqual(rows[0]['time'], conv_time_DE_str(datetime(2026, 1, 2, 3, 9, 5)))    # the oldest 5 dropped
        row = rows[0]
        self.assertEqual(len(row['own_call']), CONN_HIST_TEXT_MAX)
        self.assertNotIn('\x1b', repr(rows))
        self.assertEqual(len(row['via']), CONN_HIST_VIA_MAX)
        self.assertTrue(all(len(v) <= CONN_HIST_TEXT_MAX for v in row['via']))
        self.assertEqual(row['ch_id'], 0)

    def test_conn_history_bad_call_and_no_mh(self):
        for bad in ('', 'MD1ÄBC', 'X' * 13, 'MD1 ABC'):
            with self.subTest(bad):
                self.assertFalse(self.slow(self.op, call=bad)['ok'])
        self.mh.get_conn_hist_by_call.assert_not_called()
        self.core.get_mh = lambda: None
        self.assertEqual(self.slow(self.op, call='MD1ABC')['result'], {'rows': [], 'more': False})

    def test_conn_history_pages_reach_all(self):
        """ more than 1000 entries: page by page (skip = rows so far) every entry comes exactly once, newest page
            first, each page oldest first; skip out of range is refused """
        n = 1234
        self.mh.get_conn_hist_by_call.return_value = _hist('MD1ABC', n, tx_bytes_n=0)
        for i, ent in enumerate(self.mh.get_conn_hist_by_call.return_value):
            ent['tx_bytes_n'] = i                                        # the index, to check order and gaps
        got, skip, pages = [], 0, 0
        while True:
            done = self.slow(self.op, call='MD1ABC', skip=skip)
            self.assertTrue(done['ok'], done)
            rows = done['result']['rows']
            got = [r['tx_bytes_n'] for r in rows] + got
            skip += len(rows)
            pages += 1
            if not done['result']['more']:
                break
        self.assertEqual(got, list(range(n)))
        from UserDB.userdb_fields import CONN_HIST_ROWS_MAX, CONN_HIST_SKIP_MAX
        self.assertEqual(pages, -(-n // CONN_HIST_ROWS_MAX))
        self.assertEqual(self.slow(self.op, call='MD1ABC', skip=n + 5)['result'], {'rows': [], 'more': False})
        for bad in (-1, CONN_HIST_SKIP_MAX + 1):
            self.assertFalse(self.slow(self.op, call='MD1ABC', skip=bad)['ok'], bad)

    # -- symbols
    def test_symbols(self):
        ais = mock.Mock(spec=['get_symbol_fm_node_tab'])
        ais.get_symbol_fm_node_tab.side_effect = lambda c: ('/', '-') if c == 'MD1ABC' else None
        self.core.get_aprs_ais = lambda: ais
        got = self.op.query('userdb.symbols', calls=['md1abc', 'MD2XYZ', '', 'MD1ÄB', 7, 'MD1ABC'])
        self.assertEqual(got, {'MD1ABC': ['/', '-'], 'MD2XYZ': ['', ''], '7': ['', '']})
        self.assertNotIn('MD2XYZ', self.db.db)                            # reading never makes an entry
        from UserDB.userdb_fields import SYMBOLS_MAX
        self.assertEqual(SYMBOLS_MAX, 1000)
        self.op.query('userdb.symbols', calls=['MD1ABC'] * SYMBOLS_MAX)
        with self.assertRaises(Exception):
            self.op.query('userdb.symbols', calls=['MD1ABC'] * (SYMBOLS_MAX + 1))

    def test_symbol_text_from_radio_bounded(self):
        """ Security KANN 2: a symbol part from radio data has at most 2 characters, no control characters -
            in userdb.symbols, map_points and location alike (one helper) """
        ais = mock.Mock(spec=['get_symbol_fm_node_tab'])
        table = {'MD1ABC': ('/\x1b[2J', '-' * 300, 'extra'), 'MD2XYZ': 'L\x00\x07ong-text\x85'}
        ais.get_symbol_fm_node_tab.side_effect = table.get
        self.core.get_aprs_ais = lambda: ais
        got = self.op.query('userdb.symbols', calls=['MD1ABC', 'MD2XYZ'])
        self.assertEqual(got, {'MD1ABC': ['/[', '--'], 'MD2XYZ': 'Lo'})
        self.db.get_entry('MD1ABC', add_new=True).LOC = 'JO31AB'
        self.assertEqual(self.op.query('userdb.location', call='MD1ABC')[4], ['/[', '--'])

    def test_gui_asks_symbols_in_parts(self):
        from gui.UserDB.userdb_access import UserDbAccess
        from UserDB.userdb_fields import SYMBOLS_MAX
        asked = []
        with mock.patch('gui.UserDB.userdb_access.core_query',
                        side_effect=lambda o, n, calls: asked.append(len(calls)) or {c: ['/', '-'] for c in calls}):
            got = UserDbAccess(object()).symbols([f'MD{i % 10}A{i}' for i in range(2345)] + [''])
        self.assertEqual(asked, [SYMBOLS_MAX, SYMBOLS_MAX, 345])
        self.assertEqual(len(got), 2345)


class GuiFilesClean(unittest.TestCase):
    """ the three files of the R63 baseline: no POPT_CFG read of the APRS / db_maint area, no live MH / AIS """
    FILES = ('gui/UserDB/guiUserDB.py', 'gui/UserDB/guiUserDB_connHistory.py', 'gui/UserDB/guiUserDBoverview.py')

    def test_no_live_reads(self):
        for rel in self.FILES:
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
            ast.parse(src)
            for bad in ('get_CFG_aprs_ais', 'get_db_maint_cfg', 'get_MH(', 'get_AIS_mainGUI', 'get_symbol_fm_node_tab'):
                with self.subTest(f"{rel} {bad}"):
                    self.assertNotIn(bad, src)

    def test_baseline_without_them(self):
        import json
        with open(os.path.join(ROOT, 'tests', 'ui_port_arch_s2_baseline.json'), encoding='utf-8') as f:
            base = json.load(f)
        text = json.dumps(base)
        for rel in self.FILES:
            self.assertNotIn(rel, text)



class GuiConnHistoryTab(unittest.TestCase):
    """ the tab asks userdb.conn_history (core_query_then) and fills the tree from the plain rows; an answer for an
        other call than the one asked last is dropped """

    def setUp(self):
        import tkinter as tk
        try:
            self.tk = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)

    def _tab(self):
        from gui.UserDB import guiUserDB_connHistory as m
        self.root = mock.Mock()
        self.root.guiIcon.get_conn_typ_icon_16.return_value = {}
        udb_gui = mock.Mock(gui_popt_root=self.root)
        udb_gui.current_ent = mock.Mock(call_str='MD1ABC')
        return m.GuiUserDbConnHistory(self.tk, udb_gui)

    @staticmethod
    def _row(i):
        return dict(ch_id=2, own_call='MD9OWN', port_id=1, typ='AX25', image_typ='ax25', via=['MD5DIG', 'MD6DIG'],
                    duration='', tx_bytes_n=i, rx_bytes_n=5, tx_pack_n=3, rx_pack_n=4, time='02.01.26 03:04:05')

    def test_fill_and_stale(self):
        tab = self._tab()
        asked = []
        with mock.patch('gui.guiMain.ui_access.core_query_then',
                        side_effect=lambda owner, name, done, **a: asked.append((owner, name, done, a)) or 1):
            tab.update_conn_his()
            (owner, name, done, args), = asked
            self.assertEqual((owner, name, args), (self.root, 'userdb.conn_history', {'call': 'MD1ABC', 'skip': 0}))
            done(True, '', {'rows': [self._row(1), 'kein dict'], 'more': False})
        items = tab._conn_his_tab.get_children('')
        self.assertEqual(len(items), 1)
        vals = tab._conn_his_tab.item(items[0], 'values')
        self.assertEqual((vals[1], vals[4], vals[5]), ('MD9OWN', 'MD5DIG>MD6DIG', '--:--:--'))
        self.assertEqual(len(asked), 1)                         # no more: no next page
        tab._asked_call = 'MD2XYZ'                              # an other call asked meanwhile: old answer dropped
        done(True, '', {'rows': [self._row(1)] * 2, 'more': False})
        self.assertEqual(len(tab._conn_his_tab.get_children('')), 1)
        tab._asked_call = 'MD1ABC'
        done(False, 'x', None)                                  # failed: empty table, no error
        self.assertEqual(len(tab._conn_his_tab.get_children('')), 0)

    def test_all_pages_loaded(self):
        """ more than 1000 entries: the tab asks page after page until the last, all rows in the table, newest on
            top, no button and no window scroll needed """
        from UserDB.userdb_fields import CONN_HIST_ROWS_MAX
        n = 1234
        tab = self._tab()
        asked = []

        def answer(owner, name, done, call, skip):
            asked.append(skip)
            end = max(n - skip, 0)
            start = max(end - CONN_HIST_ROWS_MAX, 0)
            done(True, '', {'rows': [self._row(i) for i in range(start, end)], 'more': start > 0})
            return 1
        with mock.patch('gui.guiMain.ui_access.core_query_then', side_effect=answer):
            tab.update_conn_his()
        self.assertEqual(asked, list(range(0, n, CONN_HIST_ROWS_MAX)))
        shown = [int(tab._conn_his_tab.item(k, 'values')[6].replace('.', '').replace(',', '') or 0)
                 for k in tab._conn_his_tab.get_children('')]
        self.assertEqual(shown, list(range(n - 1, -1, -1)))     # every entry once, newest on top


if __name__ == '__main__':
    unittest.main()
