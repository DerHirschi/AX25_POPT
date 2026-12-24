"""Statistics provider 'tnc_emu' (core/statistics/tnc_provider.py) with fake TNC2-EMU ports: the attributes
TNC2EMUPort, its transport, session and KISS handler already have, plus the optional hourly ring."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hourly import HourlyCounters, hour_start
from core.statistics.hub import StatisticsHub
from core.statistics.tnc_provider import TncEmuStatProvider, emu_status, make
from core.statistics.types import Query
from stats_facade_fake import stats_facade

H0 = hour_start(1_800_000_000.0)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def emu_port(name, kind='tcp', client=True, mode='host', channels=4, active=2, rx=1000, tx=3000,
             fin=0, fout=0, dropped=0, refused=0, ring=None, running=True):
    table = SimpleNamespace(active_count=lambda: active)
    transport = SimpleNamespace(kind=kind, connected=client, rx_bytes=rx, tx_bytes=tx, peer='192.0.2.10:10093')
    if kind == 'tcp':
        transport.refused = refused
        transport.http_refused = 1 if refused else 0
    port = SimpleNamespace(port_kind='TNC2-EMU', portname=name, device_is_running=running, transport=transport,
                           session=SimpleNamespace(mode=mode, channel_count=channels, table=table),
                           kiss=SimpleNamespace(frames_in=fin, frames_out=fout), bridge_dropped=dropped)
    if ring is not None:
        port.emu_hourly = ring
    return port


def filled_ring(clock):
    ring = HourlyCounters(clock=clock)
    ring.add('clients')
    ring.seen('channels', 1)
    ring.seen('channels', 2)
    ring.add('frames_in', 10)
    ring.add('bytes_rx', 500)
    clock.now += 3600
    ring.add('clients', 2)
    ring.seen('channels', 1)
    ring.add('frames_in', 5)
    ring.add('frames_out', 7)
    ring.add('dropped')
    return ring


def ports(now):
    ring = filled_ring(Clock(now - 2 * 3600 + 60))
    return {
        7: emu_port('TF-Host', ring=ring),
        8: emu_port('KISS', kind='pty', client=False, mode='kiss', channels=1, active=0, rx=50, tx=70,
                    fin=40, fout=60, dropped=3),
        1: SimpleNamespace(portname='Funk', port_kind=''),               # a radio port: not listed
        2: SimpleNamespace(portname='Telnet'),
    }


class TestEmuStatus(unittest.TestCase):
    def test_reads_attributes(self):
        st = emu_status(emu_port('A', refused=2, fin=3, fout=4, dropped=1))
        self.assertEqual(st, {'running': True, 'transport': 'tcp', 'client': True, 'mode': 'host', 'channels': 4,
                              'active': 2, 'rx_bytes': 1000, 'tx_bytes': 3000, 'refused': 3, 'frames_in': 3,
                              'frames_out': 4, 'dropped': 1})

    def test_missing_parts(self):
        st = emu_status(SimpleNamespace(port_kind='TNC2-EMU'))        # port that failed to init
        self.assertEqual((st['running'], st['client'], st['channels'], st['rx_bytes']), (False, False, 0, 0))
        broken = emu_port('B')
        broken.session.table = None                                    # active_count() fails: 0
        self.assertEqual(emu_status(broken)['active'], 0)
        self.assertNotIn('192.0.2', repr(emu_status(emu_port('C'))))   # no client address


class TestTncProvider(unittest.TestCase):
    def setUp(self):
        self.now = H0 + 2 * 3600 + 10
        self.prov = TncEmuStatProvider(get_ports=lambda: ports(self.now), clock=lambda: self.now)

    def test_available_and_entities(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.assertEqual([(e.id, e.label) for e in self.prov.entities('port')], [('7', '7 TF-Host'), ('8', '8 KISS')])
        none = TncEmuStatProvider(get_ports=lambda: {1: SimpleNamespace(portname='x')})
        self.assertEqual(none.available(), (False, 'stat_no_tnc'))
        self.assertEqual(TncEmuStatProvider(get_ports=lambda: 1 / 0).available(), (False, 'stat_no_tnc'))

    def test_series_from_ring(self):
        q = Query(['clients', 'channels', 'frames_in', 'frames_out'], H0, H0 + 3 * 3600, resolution='hour')
        result = self.prov.series(q)
        by = {(s.metric_id, s.entity_id): s.values for s in result.series}
        self.assertEqual(by[('clients', '7')], [1.0, 2.0, None])
        self.assertEqual(by[('channels', '7')], [2.0, 1.0, None])
        self.assertEqual(by[('frames_in', '7')], [10.0, 5.0, None])
        self.assertNotIn(('clients', '8'), by)                         # no ring on port 8
        day = self.prov.series(Query(['channels', 'clients'], H0, H0 + 86400, resolution='day', entity_ids=['7']))
        vals = {s.metric_id: [v for v in s.values if v is not None] for s in day.series}
        self.assertEqual(vals, {'channels': [2.0], 'clients': [3.0]})  # peak / sum over the day
        self.assertEqual(self.prov.coverage()['hour'], H0)

    def test_no_ring_no_history(self):
        prov = TncEmuStatProvider(get_ports=lambda: {8: emu_port('K')}, clock=lambda: self.now)
        self.assertIsNone(prov.series(Query(['clients'], H0, H0 + 3600, resolution='hour')))
        self.assertEqual(prov.coverage(), {})
        kpis = {k.id: (k.title_key, k.value) for k in prov.kpis(self.now - 3600, self.now)}
        self.assertEqual(kpis['frames'][0], 'stat_k_tnc_frames_start')

    def test_table(self):
        table = self.prov.table('ports', self.now - 3600, self.now)
        self.assertEqual(table.rows, [
            ['7 TF-Host', 'tcp', 'stat_tnc_client_yes', 'host', '2/4', 0, 0, 0, 1000, 3000, 0],
            ['8 KISS', 'pty', 'stat_tnc_client_no', 'kiss', '0/1', 40, 60, 3, 50, 70, 0],
        ])
        self.assertEqual(table.total, ['Total', '', '', '', '', 40, 60, 3, 1050, 3070, 0])
        self.assertIsNone(self.prov.table('ports', self.now - 7 * 86400, self.now - 86400))
        dead = TncEmuStatProvider(get_ports=lambda: {3: emu_port('D', running=False)}, clock=lambda: self.now)
        self.assertEqual(dead.table('ports', 0, self.now).rows[0][2], 'stat_tnc_not_running')

    def test_kpis(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0, self.now)}
        self.assertEqual(kpis, {'ports': 2.0, 'clients_now': 1.0, 'channels_now': 2.0, 'frames': 22.0})
        past = {k.id for k in self.prov.kpis(H0 - 86400, H0)}
        self.assertEqual(past, {'ports', 'frames'})

    def test_snapshot_and_make(self):
        snap = self.prov.snapshot()
        self.assertEqual(sorted(snap.state['tnc_emu']), ['7', '8'])
        self.assertIsNone(make(None))
        self.assertIsNone(make(SimpleNamespace()))
        pm = SimpleNamespace(ax25_ports={7: emu_port('X')})
        self.assertEqual(len(make(SimpleNamespace(port_manager=pm)).entities()), 1)


class TestTncWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        now = time.time()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(TncEmuStatProvider(get_ports=lambda: ports(now)))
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

    def test_view_loads(self):
        self.assertTrue(self.win.model.select('tnc_emu', 'overview'))
        self.win.model.set_period('24h')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['7', '8'])
        tree = self.win._widgets[5].tree.tree
        rows = [tree.item(i, 'values') for i in tree.get_children()]
        self.assertEqual(len(rows), 3)                                  # 2 ports + total
        cells = ' '.join(str(v) for r in rows for v in r)
        self.assertNotIn('stat_tnc_', cells)                            # unit 'key': translated


if __name__ == '__main__':
    unittest.main()
