"""Statistics provider 'bbs' (core/statistics/bbs_provider.py): mail forward per partner from the public
getters of bbs/bbs_main.BBS (get_bbsQ_vars, get_fwdCfg, get_fwd_connections) with a fake BBS, the optional
hourly ring, and the views in the statistics window."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from cfg.default_config import getNew_fwdStatistic_cfg
from core.statistics.bbs_provider import BbsStatProvider, make
from core.statistics.hourly import HourlyCounters, hour_start
from core.statistics.hub import StatisticsHub
from core.statistics.types import Query
from stats_facade_fake import stats_facade

H0 = hour_start(1_800_000_000.0)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def stat(**kw):
    st = getNew_fwdStatistic_cfg()
    st.update(kw)
    return st


class FakeBBS:
    def __init__(self, ring=None, modes=None, active=('MD2BBS',)):
        self._q = {
            'MD2BBS': dict(bbs_fwd_statistic=stat(mail_pn_tx=4, mail_bl_tx=10, mail_pn_rx=2, mail_bl_rx=30,
                                                  mail_tx_rej=1, mail_rx_rej=2, mail_rx_hold=1, mail_tx_error=1,
                                                  connect_c=6, connect_e=1, bytes_tx=5000, bytes_rx=20000,
                                                  mail_tx_no=3, mail_rx_no=5, sessions_fbb=6),
                           bbs_fwd_q={'BID1': {}, 'BID2': {}}, bbs_fwd_error_c=0),
            'MD3BBS': dict(bbs_fwd_statistic=stat(mail_pn_tx=1, connect_c=2, connect_e=2, connect_fail=4,
                                                  sessions_w0rli=2),
                           bbs_fwd_q={}, bbs_fwd_error_c=3),
            'MD4BBS': dict(bbs_fwd_statistic={}, bbs_fwd_q={'BID3': {}}),        # old config: no keys
        }
        self._modes = modes or {'MD2BBS': {'fwd_mode': 'auto'}, 'MD3BBS': {'fwd_mode': 'w0rli'}}
        self._active = active
        if ring is not None:
            self.fwd_hourly = ring

    def get_bbsQ_vars(self):
        return self._q

    def get_fwdCfg(self, call):
        return self._modes.get(call, {})

    def get_fwd_connections(self):
        return [SimpleNamespace(get_dest_bbs_call=lambda c=c: c) for c in self._active]


def filled_ring(clock):
    ring = HourlyCounters(clock=clock)
    ring.add('mail_bl_tx:MD2BBS', 5)
    ring.add('mail_pn_rx:MD2BBS', 2)
    ring.add('mail_rx_no:MD2BBS', 3)
    ring.add('connect_c:MD2BBS')
    clock.now += 3600
    ring.add('mail_pn_tx:MD3BBS')
    ring.add('connect_e:MD3BBS')
    ring.add('connect_fail:MD3BBS', 2)
    ring.add('bytes_tx:MD3BBS', 700)
    return ring


class TestBbsProvider(unittest.TestCase):
    def setUp(self):
        self.now = H0 + 2 * 3600 + 30
        self.bbs = FakeBBS(ring=filled_ring(Clock(H0 + 60)))
        self.prov = BbsStatProvider(get_bbs=lambda: self.bbs, clock=lambda: self.now)

    def test_available(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.assertEqual(BbsStatProvider(get_bbs=lambda: None).available(), (False, 'stat_no_bbs'))
        empty = SimpleNamespace(get_bbsQ_vars=lambda: {})
        self.assertEqual(BbsStatProvider(get_bbs=lambda: empty).available(), (False, 'stat_no_bbs_partner'))
        self.assertEqual(BbsStatProvider(get_bbs=lambda: 1 / 0).available(), (False, 'stat_no_bbs'))
        self.assertEqual([e.id for e in self.prov.entities('partner')], ['MD2BBS', 'MD3BBS', 'MD4BBS'])

    def test_mails_table(self):
        table = self.prov.table('mails', self.now - 3600, self.now)
        self.assertEqual(table.rows[0], ['MD2BBS', 4, 10, 2, 30, 3, 5, 1, 2, 1, 1])
        self.assertEqual(table.rows[2], ['MD4BBS', 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(table.total, ['Total', 5, 10, 2, 30, 3, 5, 1, 2, 1, 1])
        self.assertIsNone(self.prov.table('mails', self.now - 7 * 86400, self.now - 86400))

    def test_links_table_mode_and_state(self):
        rows = {r[0]: r for r in self.prov.table('links', self.now - 60, self.now).rows}
        self.assertEqual(rows['MD2BBS'], ['MD2BBS', 'auto (FBB)', 'stat_bbs_state_active', 2, 6, 1, 0, 5000, 20000])
        self.assertEqual(rows['MD3BBS'][1:7], ['W0RLI', 'stat_bbs_state_error', 0, 2, 2, 4])
        self.assertEqual(rows['MD4BBS'][1:4], ['', 'stat_bbs_state_idle', 1])
        only = self.prov.table('links', self.now - 60, self.now, entity_ids=['MD3BBS'])
        self.assertEqual(len(only.rows), 1)
        self.assertIsNone(only.total)

    def test_series_from_ring(self):
        res = self.prov.series(Query(['mails_tx', 'mails_rx', 'no', 'aborts', 'connect_fail'], H0, H0 + 3 * 3600,
                                     resolution='hour'))
        by = {(s.metric_id, s.entity_id): s.values for s in res.series}
        self.assertEqual(by[('mails_tx', 'MD2BBS')], [5.0, 0.0, None])
        self.assertEqual(by[('mails_rx', 'MD2BBS')], [2.0, 0.0, None])
        self.assertEqual(by[('no', 'MD2BBS')], [3.0, 0.0, None])
        self.assertEqual(by[('aborts', 'MD3BBS')], [0.0, 1.0, None])
        self.assertEqual(by[('connect_fail', 'MD3BBS')], [0.0, 2.0, None])
        self.assertEqual(self.prov.coverage()['hour'], H0)

    def test_without_ring(self):
        prov = BbsStatProvider(get_bbs=lambda: FakeBBS(), clock=lambda: self.now)
        self.assertIsNone(prov.series(Query(['mails_tx'], H0, H0 + 3600, resolution='hour')))
        self.assertEqual(prov.coverage(), {})
        kpis = {k.id: (k.title_key, k.value) for k in prov.kpis(self.now - 3600, self.now)}
        self.assertEqual(kpis['mails'], ('stat_k_bbs_mails_reset', 47.0))
        self.assertEqual(kpis['aborts'], ('stat_k_bbs_aborts_reset', 3.0))

    def test_kpis(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0, self.now)}
        self.assertEqual(kpis, {'partners': 3.0, 'queued': 3.0, 'active': 1.0, 'mails': 8.0, 'aborts': 1.0})
        past = {k.id for k in self.prov.kpis(H0 - 86400, H0)}
        self.assertEqual(past, {'partners', 'mails', 'aborts'})

    def test_broken_parts(self):
        bbs = FakeBBS()
        bbs.get_fwdCfg = lambda c: 1 / 0
        bbs.get_fwd_connections = lambda: 1 / 0
        prov = BbsStatProvider(get_bbs=lambda: bbs, clock=lambda: self.now)
        rows = prov.table('links', self.now - 60, self.now).rows
        self.assertEqual(rows[0][1:3], ['FBB', 'stat_bbs_state_idle'])     # mode from the sessions only
        bbs._q['MD2BBS']['bbs_fwd_statistic']['mail_pn_tx'] = 'x'
        self.assertEqual(prov.table('mails', self.now - 60, self.now).rows[0][1], 0)

    def test_snapshot_and_make(self):
        snap = self.prov.snapshot()
        self.assertEqual(snap.state['bbs']['MD2BBS']['mail_rx_no'], 5)
        self.assertIsNone(make(None))
        self.assertIsNone(make(SimpleNamespace()))
        self.assertIsInstance(make(SimpleNamespace(get_bbs=lambda: None)), BbsStatProvider)


class TestBbsWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        bbs = FakeBBS(ring=filled_ring(Clock(time.time() - 1800)))
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(BbsStatProvider(get_bbs=lambda: bbs))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_every_view_loads(self):
        for view in ('mails', 'links'):
            self.assertTrue(self.win.model.select('bbs', view))
            self.win.model.set_period('24h')
            self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
            self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['MD2BBS', 'MD3BBS', 'MD4BBS'])
        tree = self.win._widgets[4].tree.tree
        cells = ' '.join(str(v) for i in tree.get_children() for v in tree.item(i, 'values'))
        self.assertEqual(len(tree.get_children()), 4)                      # 3 partners + total
        self.assertNotIn('stat_bbs_state', cells)                          # unit 'key' translated
        self.assertTrue(self.win._widgets[1].fig.axes[0].patches)          # sessions stacked per partner


if __name__ == '__main__':
    unittest.main()
