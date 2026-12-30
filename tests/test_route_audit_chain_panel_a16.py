"""PRIO 144 A16 (R83, DEV-GUI-2; sketch DEV-Plan-Wizard/berichte/SKIZZE_PRIO144_AX25_CONNECT_KETTE.md, F1-F4): the
panel "Connect chain" of the route audit's AX.25 area and the shared ChainPanel (gui/netmap/chain_panel.py).

Pure (gui/route_audit/chains.py): the history chain of the route id first (connects of the period, the
destination's last heard time), the ways of net.route after it without the same digis again, a mixed chain over
nodes with its connects (stages), more than 8 digis: copy only, "check way" with net.station (heard, stale,
unknown). Window: the panel beside the connect events only in the AX.25 area; choosing a route asks net.route
(dest, mode 'all', max_hops 12) - no chan.connect, no routing.trace; a refresh keeps the chain chosen; the remote
operator's local_only refusal shows 'only admin'; "check way" asks net.route again and net.station per link and
sends nothing; Connect... opens the connect dialog with 'CALL DIGI1 DIGI2' and the port. Load: 20 routes with 8
digis, 3 chains x 12 hops. NET/ROM: the first connect with its digis into the dialog. Invented calls only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.statistics.hub import StatisticsHub
from tests.stats_facade_fake import stats_facade
from tests.test_route_audit import FakeMH, provider
from tests.test_route_audit_window import clock_at_now

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'netgraph')
T0 = 1_800_000_000.0


def answer(name):
    with open(os.path.join(FIX, name + '.json'), encoding='utf-8') as f:
        return json.load(f)['answer']


def en(key):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, 1)


def route(name, dest):
    from gui.netmap import model
    return model.parse_route(answer(name), dest)


def long_route(dest, n_paths=3, hops=12):
    """ net.route as the core answers a long way: n_paths ways of hops links, the last one mixed """
    paths = []
    for p in range(n_paths):
        calls = ['MD1NOD'] + [f'MD{p + 2}D{k:02d}' for k in range(hops - 1)] + [dest]
        rows = [[a, b, 'reported' if k % 3 else 'proven', 100, 'mh', 'digi']
                for k, (a, b) in enumerate(zip(calls, calls[1:]))]
        digis = calls[1:-1]
        mixed = p == n_paths - 1
        stages = ([{'at': 'MD1NOD', 'kind': 'ax25', 'to': calls[6], 'via': calls[1:6], 'port': 1, 'cert': 'reported',
                    'connect': f"C {calls[6]} via {' '.join(calls[1:6])}"},
                   {'at': calls[6], 'kind': 'node_connect', 'to': dest, 'via': calls[7:-1], 'port': -1,
                    'cert': 'uncertain', 'connect': f"C {dest} via {' '.join(calls[7:-1])}"}] if mixed else
                  [{'at': 'MD1NOD', 'kind': 'ax25', 'to': dest, 'via': digis, 'port': 1, 'cert': 'reported',
                    'connect': ''}])
        paths.append({'connect': '', 'cost': 100 * hops, 'hops': rows, 'kind': 'mixed' if mixed else 'ax25',
                      'mode': ('short', 'best', 'safe')[p % 3], 'port': 1, 'reason': 'too_many_digis',
                      'stages': stages})
    return {'dest': dest, 'dest_known': True, 'nearest': None, 'paths': paths, 'truncated': False}


class TestChains(unittest.TestCase):
    def test_history_first_with_the_period_and_the_target(self):
        from gui.route_audit import chains as cc
        hist = cc.history_chain(en, '1|MD7USR|MD9DIG', {'connects': 5, 'ok': 4, 'heard': T0 - 600}, '7 days',
                                now=T0)
        self.assertEqual(hist.title, 'Chain 1: history, 1 digis')
        self.assertEqual(hist.rows, [('MD9DIG', 'proven', '4 of 5 connects ok (7 days)'),
                                     ('MD7USR', 'proven', 'destination, last heard 10 min ago')])
        self.assertEqual((hist.dial, hist.port, hist.copy, hist.text),
                         ('MD7USR MD9DIG', 1, 'C MD7USR via MD9DIG', 'C MD7USR via MD9DIG'))

    def test_history_without_ok_is_uncertain(self):
        from gui.route_audit import chains as cc
        hist = cc.history_chain(en, '2|MD7USR|MD9DIG,MD8DIG', {'connects': 3, 'ok': 0}, '24 h')
        self.assertEqual({r[1] for r in hist.rows}, {'uncertain'})
        self.assertIn(en('nm_nr_has_uncertain'), hist.text)
        self.assertEqual((hist.dial, hist.port), ('MD7USR MD9DIG MD8DIG', 2))

    def test_graph_way_with_the_same_digis_not_twice(self):
        from gui.route_audit import chains as cc
        r = route('net_route_ax25', 'MD7USR')
        self.assertEqual(cc.graph_chains(en, r, ['MD9DIG']), [])
        hist = cc.history_chain(en, '1|MD7USR|MD9DIG', {}, '7 days', r)
        self.assertEqual(hist.rows[0][1:], ('proven', 'heard directly (MH)'))     # the graph's certainty in it
        other = cc.graph_chains(en, r, ['MD8DIG'])
        self.assertEqual([c.title for c in other], ['Chain 2: short, 1 digis'])
        self.assertEqual(other[0].rows, [('MD9DIG', 'proven', 'heard directly (MH)'),
                                         ('MD7USR', 'reported', 'heard via MD9DIG (MH)')])

    def test_mixed_chain_over_a_node(self):
        from gui.route_audit import chains as cc
        [chain] = cc.graph_chains(en, route('net_route_mixed', 'MD8USR'))
        self.assertEqual(chain.title, 'Chain 2: short, 2 connects over nodes')
        self.assertEqual(chain.rows[-1], ('MD8USR', 'uncertain', 'connect at node MD2NBA'))
        self.assertEqual((chain.dial, chain.port), ('MD2NBA MD9DIG', 1))           # the first connect only
        self.assertEqual(chain.copy, 'C MD2NBA via MD9DIG\nC MD8USR')
        self.assertIn(en('nm_nr_has_uncertain'), chain.text)

    def test_more_than_eight_digis_copy_only(self):
        from gui.route_audit import chains as cc
        digis = ','.join(f'MD{k}DG' for k in range(9))
        hist = cc.history_chain(en, f'1|MD7USR|{digis}', {}, '7 days')
        self.assertEqual((hist.dial, hist.text), ('', en('ra_cc_too_many')))
        self.assertTrue(hist.copy.startswith('C MD7USR via MD0DG'))
        for chain in cc.graph_chains(en, route_of(long_route('MD7USR'))):
            self.assertEqual(len(chain.rows), 12)
            if 'over nodes' not in chain.title:
                self.assertEqual(chain.dial, '')            # net.route: too_many_digis, no connect

    def test_check_way(self):
        from gui.route_audit import chains as cc
        [chain] = cc.graph_chains(en, route('net_route_ax25', 'MD7USR'))
        out = cc.checked(en, chain, {'MD9DIG': {'known': True, 'last': T0 - 120},
                                     'MD7USR': {'known': True, 'last': T0 - 3 * 86400}}, now=T0)
        self.assertEqual(out.rows, [('MD9DIG', 'proven', 'heard directly (MH) · heard 2 min ago'),
                                    ('MD7USR', 'uncertain', 'heard via MD9DIG (MH) · not heard for 3 d')])
        out = cc.checked(en, chain, {'MD9DIG': {'known': False}, 'MD7USR': None}, now=T0)
        self.assertEqual(out.rows[0][1:], ('uncertain', 'heard directly (MH) · not in the net picture'))
        self.assertEqual(out.rows[1], chain.rows[1])        # no answer: as it was
        self.assertEqual((out.dial, out.copy), (chain.dial, chain.copy))

    def test_route_id_and_dial(self):
        from gui.netmap.chain_panel import dial_of
        from gui.route_audit import chains as cc
        self.assertEqual(cc.split_route_id('3|MD7USR|MD9DIG,MD8DIG'), (3, 'MD7USR', ['MD9DIG', 'MD8DIG']))
        self.assertEqual(cc.split_route_id('x|MD7USR|'), (-1, 'MD7USR', []))
        self.assertEqual(cc.split_route_id('nonsense'), (-1, '', []))
        self.assertEqual(dial_of('C md7usr via MD9DIG MD8DIG'), 'MD7USR MD9DIG MD8DIG')
        self.assertEqual(dial_of(''), '')


def route_of(raw):
    from gui.netmap import model
    return model.parse_route(raw, raw['dest'])


class AsyncFacade:
    """ the stats facade (real stats.* handlers) plus query_async for net.route / net.station: recorded, answered
    by the test """

    def __init__(self, core):
        self.inner = stats_facade(core)
        self.origin, self.role = 'local', 'admin'
        self.asked, self.cancelled, self.calls = [], [], []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def call(self, name, /, **args):
        self.calls.append(name)
        return self.inner.call(name, **args)

    def query_async(self, name, args=None, done=None, owner=None):
        self.asked.append((name, dict(args or {}), done))
        return len(self.asked)

    def cancel(self, ticket):
        self.cancelled.append(ticket)

    def answer(self, name, value, ok=True, error=''):
        for i, (n, _a, done) in enumerate(self.asked):
            if n == name and done is not None:
                self.asked[i] = (n, _a, None)
                done(ok, error, value)
                return True
        return False


class TestWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.client = AsyncFacade(core)
        self.presets = []
        conn_win = SimpleNamespace(preset_ent=lambda call, port: self.presets.append((call, port)))
        manager = SimpleNamespace(open_new_conn_win=lambda: None, new_conn_win=conn_win)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=manager,
                                        get_ui_client=lambda: self.client, ui_client=self.client)
        clock_at_now(self)
        # the fake is no UiClient (main_of finds none): the panel's net.* queries reach it here, stats.* go on
        from gui.guiMain import ui_access
        real_ask, real_cancel = ui_access.core_query_async, ui_access.core_query_cancel

        def ask(owner, name, done, /, **args):
            if name.startswith('net.'):
                return self.client.query_async(name, args, done)
            return real_ask(owner, name, done, **args)

        def cancel(owner, ticket):
            if 0 < ticket <= len(self.client.asked):
                self.client.cancel(ticket)
            else:
                real_cancel(owner, ticket)
        for name, fnc in (('core_query_async', ask), ('core_query_cancel', cancel)):
            patcher = mock.patch(f'gui.guiMain.ui_access.{name}', fnc)
            patcher.start()
            self.addCleanup(patcher.stop)
        lang = mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', lambda: 1)
        lang.start()
        self.addCleanup(lang.stop)
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def choose(self, path=('MD8DIG', 'MD9DIG')):
        self.win._nav.selection_set('ax25_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows))
        idx = next(i for i, r in enumerate(self.win._rows) if r[2] == list(path))
        self.win._table.tree.selection_set(str(idx))
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._cc.chains))
        return self.win._rows[idx]

    def net_route(self, dest='MD1AAA'):
        raw = answer('net_route_ax25')
        raw = json.loads(json.dumps(raw).replace('MD7USR', dest))
        self.assertTrue(self.client.answer('net.route', raw))
        self.root.update()

    def names(self):
        return [a[0] for a in self.client.asked]

    def test_panel_only_in_the_ax25_area_beside_the_events(self):
        self.assertFalse(self.win._cc.winfo_ismapped())
        self.choose()
        self.assertTrue(self.win._cc.winfo_ismapped())
        self.assertIs(self.win._cc.master, self.win._detail.master)        # one row: no extra height
        self.win._nav.selection_set('suggestions')
        self.root.update()
        self.assertFalse(self.win._cc.winfo_ismapped())

    def test_route_chosen_asks_net_route_and_sends_nothing(self):
        self.choose()
        cc = self.win._cc
        self.assertEqual(cc.chain_box.cget('values')[0], 'Chain 1: history, 2 digis')
        self.assertEqual([r[0] for r in cc.chains[0].rows], ['MD8DIG', 'MD9DIG', 'MD1AAA'])
        self.assertEqual(self.client.asked[-1][:2], ('net.route', {'dest': 'MD1AAA', 'mode': 'all',
                                                                   'max_hops': 12}))
        self.net_route()
        self.assertEqual(len(cc.chains), 2)                     # the graph's way over MD9DIG only: a second one
        self.assertEqual(cc.chains[1].title, 'Chain 2: short, 1 digis')
        self.assertNotIn('routing.trace', self.names())
        self.assertEqual(self.client.calls, [])                  # no command (chan.connect ...) at all

    def test_connect_opens_the_dialog_with_digis_and_port(self):
        self.choose()
        self.assertEqual(str(self.win._cc.connect_btn.cget('state')), 'normal')
        self.assertTrue(self.win._cc.connect())
        self.assertEqual(self.presets, [('MD1AAA MD8DIG MD9DIG', 1)])
        self.assertEqual(self.win._cc.copy(), 'C MD1AAA via MD8DIG MD9DIG')
        self.assertEqual(self.client.calls, [])

    def test_refresh_keeps_the_chain_chosen(self):
        self.choose()
        self.net_route()
        cc = self.win._cc
        cc.chain_box.current(1)
        cc.show(1)
        n = self.names().count('net.route')
        self.win._cc_show(self.win._cc_for, self.win._cc_facts)      # what a refresh's route_detail does
        self.assertEqual(cc.index, 1)
        self.assertEqual(self.names().count('net.route'), n)      # the same route: not asked again

    def test_remote_operator_sees_only_admin(self):
        from gui.guiMain import ui_access
        self.choose()
        self.client.answer('net.route', None, ok=False, error=f'net.route: {ui_access.LOCAL_ONLY}')
        self.root.update()
        cc = self.win._cc
        self.assertEqual(cc.label.cget('text'), en('ra_cc_only_admin'))
        self.assertEqual(str(cc.check_btn.cget('state')), 'disabled')
        self.assertEqual(len(cc.chains), 1)                     # the history chain stays usable
        self.win._cc_show(self.win._cc_for, self.win._cc_facts)
        self.assertEqual(cc.label.cget('text'), en('ra_cc_only_admin'))

    def test_check_way_asks_route_and_stations(self):
        self.choose()
        self.net_route()
        cc = self.win._cc
        n = len(self.client.asked)
        cc.check_btn.invoke()
        self.assertEqual(self.client.asked[n][:2], ('net.route', {'dest': 'MD1AAA', 'mode': 'all',
                                                                  'max_hops': 12}))
        self.net_route()
        asked = [a[:2] for a in self.client.asked[n + 1:]]
        self.assertEqual(asked, [('net.station', {'call': c}) for c in ('MD8DIG', 'MD9DIG', 'MD1AAA')])
        now = time.time()
        for call in ('MD8DIG', 'MD9DIG', 'MD1AAA'):
            self.client.answer('net.station', {'call': call, 'known': call != 'MD8DIG', 'last': now - 60})
        self.root.update()
        rows = cc.chains[0].rows
        self.assertTrue(rows[0][2].endswith(en('ra_cc_check_unknown')))
        self.assertEqual(rows[0][1], 'uncertain')
        self.assertIn('heard 1 min ago', rows[1][2])
        self.assertEqual(str(cc.check_btn.cget('state')), 'normal')
        self.assertEqual(self.client.calls, [])

    def test_other_route_and_close_cancel_the_open_query(self):
        self.choose()
        ticket = len(self.client.asked)                         # net.route of the first route, not answered
        self.win._cc_show('1|MD3CCC|MD7DIG', {})
        self.assertEqual(self.client.cancelled, [ticket])
        self.assertEqual(self.client.asked[-1][1]['dest'], 'MD3CCC')
        self.net_route('MD1AAA')                                # the old answer came late: not shown
        self.assertEqual(self.win._cc.chains[0].rows[-1][0], 'MD3CCC')
        self.win.destroy_win()
        self.assertEqual(self.client.cancelled, [ticket, ticket + 1])
        del self.win
        self.hub.stop(timeout=2.0)
        self.root.destroy()


class TestPanelLoad(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_twenty_routes_eight_digis_and_three_long_chains(self):
        from gui.netmap.chain_panel import ChainPanel
        from gui.route_audit import chains as cc
        panel = ChainPanel(self.root, 'x', [('link', 'Link', 90), ('cert', 'Cert', 75), ('reason', 'Reason', 230)],
                           'Copy', 'Connect…', check_text='Check', on_check=lambda: None, height=3)
        panel.pack(fill=tk.BOTH, expand=True)
        self.root.geometry('640x200')
        self.root.update_idletasks()
        start = time.monotonic()
        for i in range(20):
            digis = ','.join(f'MD{k}D{i:02d}' for k in range(8))
            hist = cc.history_chain(en, f'1|MD7U{i:02d}|{digis}', {'connects': 9, 'ok': 7, 'heard': T0}, '7 days',
                                    now=T0)
            raw = long_route(f'MD7U{i:02d}')
            panel.set_chains([hist] + cc.graph_chains(en, route_of(raw), digis.split(',')))
            self.root.update()
            self.assertEqual(len(panel.chains), 4)
            self.assertEqual(str(panel.connect_btn.cget('state')), 'normal')     # 8 digis: still a connect
            for k in range(4):
                panel.show(k)
            self.assertEqual(len(panel.tree.get_children()), 12)                  # a 12 hop way all shown
        self.assertLess(time.monotonic() - start, 10.0)
        self.assertLessEqual(panel.winfo_reqwidth(), 640)                         # the label wraps


class TestNetromFirstConnect(unittest.TestCase):
    def test_first_connect_with_its_digis(self):
        from gui.netmap import model
        from gui.netmap.frames import NetromFrame
        raw = answer('net_nr_route_chain')
        raw['chains'][0]['links'][0]['connect'] = 'C MD2NBA via MD9DIG'
        result = model.parse_nr_route(raw, 'MD7USR')
        frame = SimpleNamespace(s=en)
        chain = NetromFrame._panel_chain(frame, 0, result.chains[0])
        self.assertEqual((chain.dial, chain.port), ('MD2NBA MD9DIG', 2))
        self.assertEqual(chain.copy, 'C MD2NBA via MD9DIG\nC MD4DST\nC MD7USR')


if __name__ == '__main__':
    unittest.main()
