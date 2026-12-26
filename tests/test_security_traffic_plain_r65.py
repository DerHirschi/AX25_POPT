"""
R65 live finding (security window, tab Traffic): the tables stayed empty, "data not readable: TypeError: not plain
data: key tuple". core/security/traffic.py snapshot() gave the service/port keys as tuples; core/ui_port/plain.plain()
takes str and int keys only (S2 hardening), so the whole security.window answer of that tab failed. Now the keys
are 'service|port' (traffic.key_str), the readers (gui model, SEC TRAFFIC, statistics provider) read both forms
(traffic.split_key). IPs from RFC 5737, ports 10093+.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib
import logging
import pkgutil
import shutil
import tempfile
import unittest
from unittest import mock

import core.security.security_ui_window as W
import core.security.traffic as traffic_mod
import core.ui_port as ui_port
from core.security import cli_view
from core.security.traffic import TrafficMonitor, key_str, split_key
from core.ui_port import areas
from core.ui_port.plain import plain
from core.ui_port.queries import QUERIES, SNAPSHOTS
from gui.security import model
from gui.security.security_window import TAB_PARTS
from tests import test_security_gui as base
from tests.test_security_ui_window_r63 import World
from tests.test_ui_port_s2_facade import fake_core

IP_A, IP_B = '192.0.2.10', '198.51.100.7'


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class TestKeys(unittest.TestCase):
    def test_key_str_and_back(self):
        self.assertEqual(key_str('axip', 3), 'axip|3')
        self.assertEqual(split_key('axip|3'), ('axip', 3))
        self.assertEqual(split_key('web_bbs|-1'), ('web_bbs', -1))

    def test_old_tuple_keys_still_read(self):
        self.assertEqual(split_key(('axip', 3)), ('axip', 3))
        self.assertEqual(split_key(['gui', -1]), ('gui', -1))

    def test_bad_keys_never_raise(self):
        self.assertEqual(split_key('axip'), ('axip', -1))
        self.assertEqual(split_key('axip|x'), ('axip', -1))
        self.assertEqual(split_key(()), ('', -1))

    def test_monitor_snapshot_is_plain(self):
        clock = Clock(1_800_000_000.0)
        mon = TrafficMonitor(clock=clock)
        mon.count('axip', IP_A, rx=100, tx=50, port_id=3)
        mon.count('web_bbs', IP_B, rx=10, port_id=-1)
        clock.t += 61
        mon.tick()
        mon.count('axip', IP_A, rx=7, port_id=3)
        snap = plain(mon.snapshot())                     # raised TypeError before the fix
        self.assertEqual(snap['services']['axip|3'][:2], [107, 50])
        self.assertIn('axip|3', snap['current_minute']['data'])
        self.assertTrue(snap['minutes'])
        self.assertIn('axip|3', snap['minutes'][-1][1])

    def test_counter_check_tuple_key_fails_plain(self):
        # what the old form did: the same snapshot with tuple keys is refused by plain()
        mon = TrafficMonitor(clock=Clock(1_800_000_000.0))
        mon.count('axip', IP_A, rx=1, port_id=3)
        with mock.patch.object(traffic_mod, 'key_str', lambda service, port_id: (service, port_id)):
            with self.assertRaisesRegex(TypeError, 'key tuple'):
                plain(mon.snapshot())


class TestSecurityWindowTraffic(unittest.TestCase):
    """ the real engine with traffic, through the facade (security.window) and the readers """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_r65_tr_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = base.Clock(base.window_now())
        self.eng, self.sec = base.make_engine(self.dir, self.clock)
        self.eng.register_service('axip', proto='udp', port_id=3, local=('0.0.0.0', 10093))
        self.eng.register_service('web_bbs', proto='tcp', port_id=-1, local=('127.0.0.1', 10094))
        self.eng.count('axip', IP_A, rx=600, tx=300, port_id=3)
        self.eng.count('web_bbs', IP_B, rx=120, port_id=-1)
        self.eng.report('axip', '203.0.113.9', 'crc_error', 3)
        self.eng.pump()
        self.clock.ts += 61
        self.eng.tick()
        self.eng.count('axip', IP_A, rx=60, port_id=3)
        self.eng.publish_snapshot()
        self.w = World(self, self.sec)

    def window(self, parts):
        ok, err, res = self.w.ask('security.window', parts=list(parts), known=None)
        self.assertTrue(ok, err)
        return res

    def test_traffic_tab_answer(self):
        res = self.window(TAB_PARTS['traffic'])
        self.assertEqual(res['truncated'], [])
        rows = {iid: vals for iid, vals, _tags in model.traffic_rows(res)}
        self.assertEqual(set(rows), {'axip|3', 'web_bbs|-1'})
        self.assertEqual(rows['axip|3'][2], 'UDP')
        self.assertEqual(rows['axip|3'][6], model.fmt_bytes(660))
        series = model.minute_series(res, ('axip', 3))
        self.assertEqual(series[-1], (600, 300))
        self.assertEqual(model.minute_series(res)[-1], (720, 300))

    def test_every_tab_answer(self):
        # every tab of the window, and all parts at once (a tab not in TAB_PARTS gets all)
        for tab, parts in list(TAB_PARTS.items()) + [('all', W.WINDOW_PARTS)]:
            with self.subTest(tab=tab):
                res = self.window(parts)
                self.assertTrue(res['active'])
                self.assertEqual(plain(res), res)

    def test_counter_check_window_with_tuple_keys(self):
        # the live failure: tuple keys in the traffic part make security.window fail (_fit -> plain -> TypeError)
        with mock.patch.object(traffic_mod, 'key_str', lambda service, port_id: (service, port_id)):
            self.eng.publish_snapshot()
            ok, err, _res = self.w.ask('security.window', parts=list(TAB_PARTS['traffic']), known=None)
        self.assertFalse(ok)
        self.assertIn('key tuple', str(err))

    def test_sec_traffic_cli(self):
        text = cli_view.show_traffic(self.sec.snapshot())
        self.assertIn('axip', text)
        self.assertIn('10093', text)
        self.assertNotIn('No IP services', text)

    def test_stat_provider_table(self):
        from core.security.stat_provider import SecurityStatProvider
        prov = SecurityStatProvider(lambda: self.sec, clock=lambda: self.clock())
        table = prov.table('traffic', self.clock() - 3600, self.clock())
        by_port = {r[1]: r for r in table.rows}
        self.assertEqual(by_port['3'][2:5], ['udp', 660, 300])


def _load_registry():
    for mod in pkgutil.iter_modules(ui_port.__path__):
        importlib.import_module('core.ui_port.' + mod.name)
    areas.load()


class TestSnapshotsPlainRatchet(unittest.TestCase):
    """ every registered snapshot of the facade against the test core: what it gives must pass plain(); a key of
    another type than str/int is the class of this finding. A snapshot that cannot run on the bare test core is
    counted, not failed (its data need the real core). """

    def test_snapshots_plain(self):
        _load_registry()
        core = fake_core()
        ran, skipped, bad = [], [], []
        logging.disable(logging.CRITICAL)           # snapshots of the bare test core log their missing parts
        self.addCleanup(logging.disable, logging.NOTSET)
        for name, snap in sorted(SNAPSHOTS.items()):
            try:
                value = snap.fnc(core)
            except Exception:           # noqa: BLE001  needs the real core
                skipped.append(name)
                continue
            try:
                plain(value)
                ran.append(name)
            except TypeError as ex:
                if 'key' in str(ex):
                    bad.append(f'{name}: {ex}')
                else:
                    skipped.append(name)    # a mock value of the test core, no real data
        self.assertEqual(bad, [])
        self.assertGreaterEqual(len(ran), 2, f'ran {ran}, skipped {skipped}')

    def test_queries_without_args_plain(self):
        # the same for every query that takes no arguments (the facade's _answer runs plain() on it)
        _load_registry()
        core = fake_core()
        ran, bad = [], []
        logging.disable(logging.CRITICAL)           # queries of the bare test core log their missing parts
        self.addCleanup(logging.disable, logging.NOTSET)
        for name, q in sorted(QUERIES.items()):
            if q.kind == 'snapshot' or q.args:
                continue
            try:
                value = q.fnc(core)
            except Exception:           # noqa: BLE001  needs the real core
                continue
            try:
                plain(value)
                ran.append(name)
            except TypeError as ex:
                if 'key' in str(ex):
                    bad.append(f'{name}: {ex}')
        self.assertEqual(bad, [])
        self.assertGreaterEqual(len(ran), 1, ran)


if __name__ == '__main__':
    unittest.main()
