"""TW-P147-3 (R75, Testwache PRIO 147): bbs.fwd_queue (1.2 MB at the live size of 7000 rows) and bbs.fwd_q_state
(every open entry of every partner: 251 KB at x1, 2.5 MB at x10) broke off over the network. Now bbs.fwd_q_state
has counts only, the entries come in pages: bbs.fwd_queue_page (the loaded table, filtered, newest first) and
bbs.fwd_q_partner (one partner's queue / next queue); the forward window reads them page after page
(gui/bbs_gui/bbs_pages.PageReader), the first page shows at once. Inflated pseudo data in live form x1/x10/x20/x50
(memory: lasttests-aufgeblasene-liveformen), invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port as bp
from core.ui_port import wire
from core.ui_port.queries import QUERIES, SNAPSHOTS
from tests.display_ok import display_ok

FACTORS = (1, 10, 20, 50)
QUEUE_X1, NODES_X1 = 7000, 100
T0 = datetime(2026, 12, 1, 8, 0, 0)


def table_rows(n: int) -> list:
    """ rows as bbs.fwd_queue_load stores them (text), live form: FWDID, BID, from, from_bbs, to, to_bbs, fwd_bbs,
        typ, subject, size, flag, tx_time """
    return [[str(100000 + i), f'{i:06d}_MD{i % 10}BBS'[:12], f'MD{i % 10}U{i % 26:02d}',
             f'MD{i % 10}BBS.#XX.DEU.EU', 'ALL' if i % 3 else f'MD{(i + 7) % 10}USR',
             f'MD{(i + 3) % 10}BBS.#YY.DEU.EU' if i % 3 == 0 else 'WW', f'MD{(i + 5) % 10}B{i % 100:02d}',
             'B' if i % 3 else 'P', f'Rundspruch Nummer {i} zum Thema Packet-Radio und mehr', str(1500 + i % 9000),
             'F' if i % 4 else 'S=', (T0 + timedelta(seconds=i)).strftime('%Y-%m-%d %H:%M:%S')] for i in range(n)]


class Bbs:
    """ the getters of the forward queue facade, filled in live form """
    def __init__(self, factor: int):
        self.nodes = [f'MD{i % 10}B{i // 10:03d}' for i in range(NODES_X1 * factor)]
        self.q = {c: {'bbs_fwd_q': {}, 'bbs_fwd_next_q': [], 'bbs_fwd_statistic': {'mail_pn_tx': 3}}
                  for c in self.nodes}
        for i in range(QUEUE_X1 * factor):
            var = self.q[self.nodes[i % len(self.nodes)]]
            var['bbs_fwd_q'][i] = {'bid': f'{i:06d}_MD{i % 10}BBS'[:12], 'typ': 'B' if i % 3 else 'P',
                                   'msg_size': 1500 + i % 9000, 'bytes_to_send': 1500 + i % 9000,
                                   'flag': 'F' if i % 4 else 'S='}
            var['bbs_fwd_next_q'].append(var['bbs_fwd_q'][i]['bid'])

    def get_fwdPort_vars(self):
        return {p: {'block_timer': 0, 'block_byte_c': 0, 'block_fwd_tasks': []} for p in range(8)}

    def get_bbsQ_vars(self):
        return self.q

    def get_fwdCfg(self, _call):
        return {'port_id': 1}

    def get_status_snapshot(self):
        return {'bbs_call': 'MD1OWN', 'fwd_on': True, 'partners': [], 'events': []}

    def sevenplus_inbox(self):
        return None

    def get_pms_cfg(self):
        return {'user': 'MD1OWN'}

    def fwd_partner_info(self):
        return {c: {'bps': 120.5, 'measured': 3, 'runs': 10, 'aborts': 1, 'last_good': 1.7e9, 'bl_group': 'GRP'}
                for c in self.nodes}


def core_for(factor: int, rows=None):
    bbs = Bbs(factor)
    core = SimpleNamespace(get_bbs=lambda: bbs)
    rows = table_rows(QUEUE_X1 * factor) if rows is None else rows
    setattr(core, bp.QUEUE_ATTR, {'active_only': False, 'ts': 5.0, 'rows': rows[-bp.QUEUE_ROWS_MAX:]})
    return core


def page(core, **kw):
    return QUERIES['bbs.fwd_queue_page'].fnc(core, **kw)


def size(value) -> int:
    return len(wire.dumps({'ok': True, 'value': value}).encode('utf-8'))


class TablePages(unittest.TestCase):
    def test_all_rows_come_in_pages_newest_first(self):
        core = core_for(1)
        rows, offset = [], 0
        while True:
            got = page(core, offset=offset, limit=bp.PAGE_MAX)
            rows.extend(got['rows'])
            offset += len(got['rows'])
            if not got['more']:
                break
        self.assertEqual((got['all'], got['total'], got['ts'], got['active_only']), (QUEUE_X1, QUEUE_X1, 5.0, False))
        self.assertEqual(rows, list(reversed(table_rows(QUEUE_X1))))
        self.assertEqual(page(core, limit=2, newest_first=False)['rows'], table_rows(2))

    def test_filters(self):
        core = core_for(1)
        rows = table_rows(QUEUE_X1)
        cases = (({'partner': 'md6b01'}, lambda r: r[bp.Q_FWD_BBS] == 'MD6B01'),
                 ({'typ': 'p'}, lambda r: r[bp.Q_TYP] == 'P'),
                 ({'flag': 's='}, lambda r: r[bp.Q_FLAG] == 'S='),
                 ({'text': 'NUMMER 4711 '}, lambda r: 'nummer 4711 ' in r[bp.Q_SUBJECT].lower()),
                 ({'text': '000123_md3'}, lambda r: r[bp.Q_BID] == '000123_MD3BB'),
                 ({'typ': 'P', 'flag': 'F'}, lambda r: r[bp.Q_TYP] == 'P' and r[bp.Q_FLAG] == 'F'))
        for kw, want in cases:
            with self.subTest(kw):
                got = page(core, limit=bp.PAGE_MAX, **kw)
                expect = [r for r in reversed(rows) if want(r)]
                self.assertEqual((got['total'], got['rows']), (len(expect), expect[:bp.PAGE_MAX]))
                self.assertTrue(expect)

    def test_never_loaded_and_short_rows(self):
        core = SimpleNamespace(get_bbs=lambda: None)
        self.assertEqual(page(core), {'active_only': True, 'ts': 0, 'all': 0, 'total': 0, 'offset': 0, 'rows': [],
                                      'more': False, 'notes': []})           # notes: T3 (R80), one per row
        setattr(core, bp.QUEUE_ATTR, {'active_only': True, 'ts': 1.0, 'rows': [['1', 'x'], table_rows(1)[0]]})
        self.assertEqual(page(core, typ='P')['total'], 1)          # a short row matches no filter, never raises

    def test_wrong_arguments(self):
        core = core_for(1, rows=[])
        for kw in ({'offset': -1}, {'offset': True}, {'limit': 0}, {'limit': bp.PAGE_MAX + 1}, {'partner': 'X' * 10},
                   {'typ': 'PB'}, {'flag': 'ABCD'}, {'text': 'x' * (bp.FILTER_MAX + 1)}):
            with self.subTest(kw):
                with self.assertRaises(ValueError):
                    page(core, **kw)

    def test_long_subjects_end_the_page_early(self):
        rows = table_rows(bp.PAGE_MAX)
        for row in rows:
            row[bp.Q_SUBJECT] = 'ä' * 300
        got = page(core_for(1, rows=rows), limit=bp.PAGE_MAX)
        self.assertTrue(0 < len(got['rows']) < bp.PAGE_MAX and got['more'])
        self.assertLess(size(got), wire.MAX_TEXT_BYTES)


class PartnerPages(unittest.TestCase):
    def ask(self, core, **kw):
        return QUERIES['bbs.fwd_q_partner'].fnc(core, **kw)

    def test_queue_and_next_queue(self):
        core = core_for(50, rows=[])
        call = core.get_bbs().nodes[7]
        var = core.get_bbs().q[call]
        want = bp._open_entries(var)
        rows, offset = [], 0
        while True:
            got = self.ask(core, call=call.lower(), offset=offset, limit=bp.PAGE_MAX)
            rows.extend(got['rows'])
            offset += len(got['rows'])
            if not got['more']:
                break
        self.assertEqual((rows, got['total'], got['call']), (want, len(want), call))
        nxt = self.ask(core, call=call, view='next_q', limit=3)
        self.assertEqual((nxt['rows'], nxt['total'], nxt['more']),
                         ([[b] for b in var['bbs_fwd_next_q'][:3]], len(var['bbs_fwd_next_q']), True))
        self.assertEqual(self.ask(core, call='MD9ZZZ')['total'], 0)

    def test_wrong_arguments_and_off(self):
        core = core_for(1, rows=[])
        for kw in ({'call': ''}, {'call': 'X' * 10}, {'call': 'MD1AAA', 'view': 'all'},
                   {'call': 'MD1AAA', 'limit': 0}):
            with self.subTest(kw):
                with self.assertRaises(ValueError):
                    self.ask(core, **kw)
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(JobFailed):
            self.ask(SimpleNamespace(get_bbs=lambda: None), call='MD1AAA')


class Sizes(unittest.TestCase):
    def test_state_and_pages_fit_a_wire_message_up_to_x50(self):
        for factor in FACTORS:
            core = core_for(factor)
            with self.subTest(factor=factor):
                state = SNAPSHOTS['bbs.fwd_q_state'].fnc(core)
                self.assertEqual((len(state['partners']), set(state['partners'].values())), (NODES_X1 * factor, {1}))
                self.assertLessEqual(size(state), wire.MAX_TEXT_BYTES, f'bbs.fwd_q_state x{factor}')
                for call in core.get_bbs().nodes[:3] + core.get_bbs().nodes[-2:]:
                    got = QUERIES['bbs.fwd_q_partner'].fnc(core, call=call, view='counters')
                    self.assertEqual(got['partner']['queue_n'], QUEUE_X1 // NODES_X1)
                    self.assertLessEqual(size(got), 4096)
                stats = QUERIES['bbs.fwd_q_stats'].fnc(core, limit=bp.PAGE_MAX)
                self.assertEqual((stats['total'], len(stats['rows'])), (NODES_X1 * factor, min(bp.PAGE_MAX,
                                                                                               NODES_X1 * factor)))
                self.assertLessEqual(size(stats), wire.MAX_TEXT_BYTES)
                t = time.perf_counter()
                got = page(core, limit=bp.PAGE_MAX, text='nummer 99')
                self.assertLess(time.perf_counter() - t, 2.0)
                self.assertLessEqual(size(got), wire.MAX_TEXT_BYTES)
                self.assertLessEqual(size(page(core, limit=bp.PAGE_MAX)), wire.MAX_TEXT_BYTES)
                call = core.get_bbs().nodes[0]
                self.assertLessEqual(size(QUERIES['bbs.fwd_q_partner'].fnc(core, call=call, limit=bp.PAGE_MAX)),
                                     wire.MAX_TEXT_BYTES)

    def test_old_state_was_too_big(self):
        """ counter-check: the counters, statistic and entries of every partner in the state (as before) do not
            fit at x10 """
        core = core_for(10, rows=[])
        bbs = core.get_bbs()
        old = {c: dict(bp._counters(bbs, c, v), queue=bp._open_entries(v)) for c, v in bbs.q.items()}
        self.assertGreater(size(old), wire.MAX_TEXT_BYTES)

    def test_counters_of_one_partner(self):
        core = core_for(1, rows=[])
        call = core.get_bbs().nodes[2]
        got = QUERIES['bbs.fwd_q_partner'].fnc(core, call=call, view='counters')
        self.assertEqual((got['partner']['queue_n'], got['partner']['next_n'], got['partner']['port_id']),
                         (QUEUE_X1 // NODES_X1, QUEUE_X1 // NODES_X1, 1))
        self.assertEqual(got['partner']['info']['bl_group'], 'GRP')
        self.assertIsNone(QUERIES['bbs.fwd_q_partner'].fnc(core, call='MD9ZZZ', view='counters')['partner'])


class Reader(unittest.TestCase):
    """ gui/bbs_gui/bbs_pages.PageReader without Tk: answers at once (stand-in) and over tickets """
    def setUp(self):
        self.core = core_for(1)
        self.asked = []
        self.tickets = {}

    def answer_now(self, _owner, name, done, **args):
        self.asked.append(args['offset'])
        done(True, '', QUERIES[name].fnc(self.core, **args))
        return -1

    def answer_later(self, _owner, name, done, **args):
        self.asked.append(args['offset'])
        n = len(self.asked)
        self.tickets[n] = lambda: done(True, '', QUERIES[name].fnc(self.core, **args))
        return n

    def test_reads_every_page(self):
        from gui.bbs_gui import bbs_pages
        got = []
        with mock.patch.object(bbs_pages, 'ask_soon', self.answer_now):
            r = bbs_pages.PageReader('win', 'bbs.fwd_queue_page', bp.PAGE_MAX, 20)
            r.start({'newest_first': True}, done=lambda rows, p: got.append(len(rows)))
        self.assertEqual((got, self.asked[-1], r.busy), ([QUEUE_X1], 6500, False))

    def test_stops_when_on_page_says_so_and_caps_pages(self):
        from gui.bbs_gui import bbs_pages
        got = []
        with mock.patch.object(bbs_pages, 'ask_soon', self.answer_now):
            r = bbs_pages.PageReader('win', 'bbs.fwd_queue_page', 100, 3)
            r.start({}, on_page=lambda rows, p: len(rows) < 200, done=lambda rows, p: got.append(rows))
            self.assertEqual((self.asked, got), ([0, 100], []))
            r.start({}, done=lambda rows, p: got.append(len(rows)))
        self.assertEqual(got, [300])                                # at most 3 pages

    def test_a_new_round_or_close_drops_the_old_answers(self):
        from gui.bbs_gui import bbs_pages
        got = []
        with mock.patch.object(bbs_pages, 'ask_soon', self.answer_later), \
                mock.patch.object(bbs_pages.ui_access, 'core_query_cancel') as cancel:
            r = bbs_pages.PageReader('win', 'bbs.fwd_queue_page', bp.PAGE_MAX, 20)
            r.start({}, done=lambda rows, p: got.append('old'))
            r.start({}, done=lambda rows, p: got.append(len(rows)))
            cancel.assert_called_once_with('win', 1)
            self.tickets[1]()                                       # the stale answer: dropped
            n = 2
            while r.busy:
                self.tickets[n]()
                n += 1
            self.assertEqual(got, [QUEUE_X1])
            r.start({}, done=lambda rows, p: got.append('closed'))
            r.close()
            self.tickets[n]()
        self.assertEqual(got, [QUEUE_X1])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Window(unittest.TestCase):
    """ the forward window over the facade (tests/bbs_facade_world.FacadeWorld, answers at once) """
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from bbs_facade_world import FacadeWorld
        from cfg.popt_config import POPT_CFG
        self.src = Bbs(1)
        bbs = mock.MagicMock()
        bbs.get_fwdPort_vars.side_effect = self.src.get_fwdPort_vars
        bbs.get_bbsQ_vars.side_effect = self.src.get_bbsQ_vars
        bbs.get_fwdCfg.side_effect = self.src.get_fwdCfg
        bbs.fwd_partner_info.side_effect = self.src.fwd_partner_info
        self.rows = table_rows(1234)
        bbs.get_active_fwd_q_tab.return_value = [tuple(r) for r in self.rows]
        self.world = FacadeWorld(self, bbs)
        root_win = mock.MagicMock(main_win=self.root, style=None, ui_client=self.world.client)
        root_win.guiIcon.get_conn_typ_icon_16.return_value = {}
        root_win.guiIcon.get_fwd_q_icon_16.return_value = {}
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0),
                      mock.patch('tests.bbs_fwdq_window.FwdQWindow.tasker', lambda _self: None),
                      mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: False)):
            patch.start()
            self.addCleanup(patch.stop)
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        self.win = BBS_fwd_Q(root_win)
        self.addCleanup(self.win.destroy)
        self.win._fwd_q_filter_var.set(' all')

    def test_whole_table_in_pages_newest_first(self):
        self.win._update_fwdQ_tree(force_update=True)
        self.world.pump()
        self.win._update_fwdQ_tree(force_update=True)
        ids = [self.win._tree.item(i, 'values')[0] for i in self.win._tree.get_children()]
        self.assertEqual(ids, [r[0] for r in reversed(self.rows)])

    def test_partner_counters_queue_and_statistic(self):
        from gui.bbs_gui import guiBBS_fwd_q as fq
        call = self.src.nodes[4]
        self.assertTrue(self.win.select_partner(call))
        self.win._update_routes()
        self.assertEqual(self.win._route_vars['q'].get(), f'FWD-Q: {QUEUE_X1 // NODES_X1}')
        self.win._show_route_view(fq.VIEW_FWD_Q)
        tree = self.win._route_trees[fq.VIEW_FWD_Q]
        want = bp._open_entries(self.src.q[call])
        self.assertEqual([tree.item(i, 'values')[0] for i in tree.get_children()], [r[0] for r in want])
        self.win._update_stat_tree()
        self.assertEqual(len(self.win._stat_tree.get_children()), NODES_X1)


class OverTheLine(unittest.TestCase):
    """ real GuiListener over loopback (harness of test_gui_listener_loopback_r66), a remote admin (N172) """
    def setUp(self):
        from test_gui_listener_loopback_r66 import Env
        from test_gui_net_api_r66 import PW
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.env.acc.users['MD4ADM'] = ['admin', PW, 'h-admin', False]
        self.pw = PW
        c = core_for(1)
        self.env.core.get_bbs = c.get_bbs
        setattr(self.env.core, bp.QUEUE_ATTR, getattr(c, bp.QUEUE_ATTR))

    def client(self):
        from core.ui_port.net.client import NetClient
        from test_gui_listener_loopback_r66 import LOCAL
        c = NetClient(LOCAL, self.env.port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async('MD4ADM', self.pw, lambda ok, error, info: got.append((ok, error)))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.assertTrue(got and got[0][0], got)
        return c

    def test_whole_table_and_partner_in_pages(self):
        c = self.client()
        rows, offset = [], 0
        while True:
            got = c.query('bbs.fwd_queue_page', offset=offset, limit=bp.PAGE_MAX)
            rows.extend(got['rows'])
            offset += len(got['rows'])
            if not got['more']:
                break
        self.assertEqual(len(rows), QUEUE_X1)
        self.assertEqual([list(r) for r in rows[:2]], list(reversed(table_rows(QUEUE_X1)))[:2])
        call = self.env.core.get_bbs().nodes[3]
        part = c.query('bbs.fwd_q_partner', call=call, limit=bp.PAGE_MAX)
        self.assertEqual(part['total'], QUEUE_X1 // NODES_X1)
        state = c.query('bbs.fwd_q_state')
        self.assertEqual(len(state['partners']), NODES_X1)
        self.assertEqual(c.query('bbs.fwd_q_stats', limit=bp.PAGE_MAX)['total'], NODES_X1)
        self.assertEqual(c.query('bbs.fwd_q_partner', call=call, view='counters')['partner']['queue_n'],
                         QUEUE_X1 // NODES_X1)
        self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
