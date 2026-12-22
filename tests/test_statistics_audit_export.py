"""
Audit export without GUI (U8, core/statistics/audit_export.py): lines for a sysop CLI command (ASCII, at most 79
characters, filters, cleaned) and the rotating file (new lines once, running hour waits, rotation, errors).
All calls, hosts and values are invented.
"""
import logging
import os
import tempfile
import unittest
from unittest import mock

from core.statistics import audit_export as ax
from core.statistics.log_ring import LogRing
from core.statistics.types import Event

HOUR = 1766397600.0             # a full hour (epoch s)


class FakeHub:
    def __init__(self, events=()):
        self.list = list(events)
        self.calls = 0

    def events(self, start, end, kinds=None):
        self.calls += 1
        return [(pid, ev) for pid, ev in self.list if start <= ev.ts < end]


def tr(key):
    return {'t_fail': 'Verbindung zu {entity} fehlgeschlagen ({n}x) – über 192.0.2.7',
            't_info': 'Weg neu für {entity}'}.get(key, key)


def ev(ts, sev='warn', key='t_fail', entity='MD1AAA', n=2):
    return Event(ts, 'kind_' + sev, key, {'entity': entity, 'n': n}, entity, sev)


def ring_with(*entries, clock=lambda: HOUR + 7200):
    ring = LogRing(ring_max=50, clock=clock)
    for ts, level, text in entries:
        rec = logging.LogRecord('PoPT.Test', level, __file__, 1, text, None, None)
        rec.created = ts
        ring.emit(rec)
    return ring


class TestCfg(unittest.TestCase):
    def test_defaults_off(self):
        self.assertEqual(ax.export_cfg(None), ax.DEFAULTS)
        self.assertFalse(ax.export_cfg(None)['enabled'])

    def test_clamped_and_checked(self):
        cfg = ax.export_cfg({'enabled': 1, 'max_kb': 1, 'backups': 99, 'period_s': 'x', 'severities': ['info', 'bad'],
                             'other': 5})
        self.assertEqual((cfg['enabled'], cfg['max_kb'], cfg['backups'], cfg['period_s']), (True, 16, 9, 60))
        self.assertEqual(cfg['severities'], ['info'])
        self.assertNotIn('other', cfg)
        self.assertEqual(ax.export_cfg({'severities': 'alarm'})['severities'], ['alarm', 'warn'])


class TestLines(unittest.TestCase):
    def test_ascii(self):
        self.assertEqual(ax.ascii_text('Grüße – über ∞ é ☃'), 'Gruesse - ueber inf e ?')

    def test_recent_lines_cli_safe(self):
        hub = FakeHub([('bbs', ev(HOUR + 60 * i, entity='MD1AAA', n=10 ** 40)) for i in range(30)])
        lines = ax.recent_lines(hub, tr, n=5, now=HOUR + 3600, ring=ring_with())
        self.assertEqual(len(lines), 5)
        for line in lines:
            self.assertLessEqual(len(line), ax.LINE_MAX)
            self.assertTrue(all(ord(c) < 128 for c in line), line)
            self.assertNotIn('192.0.2.7', line)
        self.assertTrue(lines[-1].endswith('~'))
        self.assertIn(' W bbs: Verbindung zu MD1AAA', lines[-1])

    def test_filters_and_log_ring(self):
        hub = FakeHub([('bbs', ev(HOUR + 10)), ('aprs', ev(HOUR + 20, 'info', 't_info', 'MD2BBB')),
                       ('sec', ev(HOUR + 30, 'alarm', entity='MD3CCC'))])
        ring = ring_with((HOUR + 40, logging.ERROR, 'port 3 down, host 198.51.100.9'),
                         (HOUR + 50, logging.WARNING, 'slow reply'))
        lines = ax.recent_lines(hub, tr, now=HOUR + 100, ring=ring)
        self.assertEqual([line[20] for line in lines], ['W', 'A', 'E', 'W'])
        self.assertNotIn('198.51.100.9', lines[2])
        self.assertIn('log/', lines[2])
        self.assertEqual(len(ax.recent_lines(hub, tr, now=HOUR + 100, ring=ring,
                                             severities=('alarm', 'warn', 'info'))), 5)
        self.assertEqual(ax.recent_lines(hub, tr, now=HOUR + 100, ring=ring, text='md3ccc')[0][22:25], 'sec')
        only_log = ax.recent_lines(hub, tr, now=HOUR + 100, ring=ring, area_ids=[ax.LOG_AREA])
        self.assertEqual(len(only_log), 2)
        self.assertEqual(len(ax.recent_lines(hub, tr, now=HOUR + 100, ring=ring, with_log=False)), 2)
        self.assertEqual(ax.recent_lines(hub, tr, now=HOUR + 100, ring=ring, hours=0.01), [])

    def test_failing_hub(self):
        class Broken:
            def events(self, *_a, **_k):
                raise RuntimeError('gone')
        self.assertEqual(ax.recent_lines(Broken(), tr, now=HOUR, ring=ring_with()), [])


class TestFileExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'logs', ax.FILE_NAME)
        self.now = [HOUR + 1800]
        self.ring = ring_with(clock=lambda: self.now[0])

    def export(self, hub, **cfg):
        exp = ax.AuditFileExport(hub, dict({'enabled': True}, **cfg), self.path, tr=tr,
                                 clock=lambda: self.now[0], ring=self.ring)
        exp._since = HOUR - 7200
        return exp

    def read(self, path=None):
        with open(path or self.path, encoding='utf-8') as inp:
            return inp.read().splitlines()

    def test_new_lines_once_running_hour_waits(self):
        hub = FakeHub([('bbs', ev(HOUR - 3600)), ('bbs', ev(HOUR)), ('net', ev(HOUR + 100, 'alarm'))])
        exp = self.export(hub)
        self.assertEqual(exp.tick(), 2)             # HOUR is the running hourly count: later
        self.assertEqual(exp.tick(), 0)
        self.now[0] = HOUR + 3600 + 5
        self.assertEqual(exp.tick(), 1)
        lines = self.read()
        self.assertEqual(len(lines), 3)
        self.assertNotIn('192.0.2.7', ''.join(lines))
        self.assertIn('Verbindung zu MD1AAA fehlgeschlagen (2x) – über', lines[0])     # file: UTF-8

    def test_log_ring_lines_once(self):
        exp = self.export(FakeHub())
        self.assertEqual(exp.tick(), 0)
        for text in ('first', 'second'):
            self.now[0] += 10
            rec = logging.LogRecord('PoPT.Port', logging.WARNING, __file__, 1, text, None, None)
            rec.created = self.now[0]
            self.ring.emit(rec)
        self.assertEqual(exp.tick(), 2)
        self.assertEqual(exp.tick(), 0)
        self.assertTrue(self.read()[1].endswith(': second'))

    def test_info_and_log_switch(self):
        hub = FakeHub([('aprs', ev(HOUR + 100, 'info', 't_info'))])
        self.assertEqual(self.export(hub).tick(), 0)
        self.assertEqual(self.export(hub, severities=['info'], log=False).tick(), 1)

    def test_rotation(self):
        hub = FakeHub()
        exp = self.export(hub, max_kb=16, backups=2)
        for i in range(400):
            hub.list.append(('bbs', ev(HOUR + 100 + i, entity=f'MD{i:04d}')))
            self.now[0] = HOUR + 101 + i
            exp.tick()
        self.assertTrue(os.path.exists(self.path + '.1'))
        self.assertTrue(os.path.exists(self.path + '.2'))
        self.assertFalse(os.path.exists(self.path + '.3'))
        self.assertLessEqual(os.path.getsize(self.path), 16 * 1024)
        self.assertIn('MD0399', self.read()[-1])

    def test_locked_file_rotation_keeps_every_line(self):
        """ LOGS>STATISTIK-6: Windows keeps a file open by an editor/scanner -> os.replace PermissionError(13).
        Every block must still be in the file; the rotation is tried again only after ROTATE_RETRY_S. """
        hub = FakeHub()
        exp = self.export(hub, max_kb=16, backups=2)
        calls = []

        def locked(*_args):
            calls.append(1)
            raise PermissionError(13, 'locked')
        with mock.patch('core.statistics.audit_export.os.replace', side_effect=locked):
            for i in range(400):
                hub.list.append(('bbs', ev(HOUR + 100 + i, entity=f'MD{i:04d}')))
                self.now[0] = HOUR + 101 + i
                exp.tick()
        lines = self.read()
        self.assertEqual(len(lines), 400)                               # nothing lost
        self.assertIn('MD0000', lines[0])
        self.assertIn('MD0399', lines[-1])
        self.assertEqual(len(calls), 1)                                 # no new try within ROTATE_RETRY_S
        self.assertEqual(exp.errors, 1)
        exp._rotate_retry_at = 0.0                                      # retry due, file free again
        hub.list.append(('bbs', ev(HOUR + 600, entity='MD9999')))
        self.now[0] = HOUR + 601
        exp.tick()
        self.assertTrue(os.path.exists(self.path + '.1'))
        new = self.read()
        self.assertEqual(len(new), 1)
        self.assertIn('MD9999', new[0])

    def test_write_error_counted_not_raised(self):
        exp = self.export(FakeHub([('bbs', ev(HOUR + 100))]))
        with mock.patch('core.statistics.audit_export.open_private', side_effect=PermissionError('no rights')):
            self.assertEqual(exp.tick(), 1)
        self.assertEqual(exp.errors, 1)

    def test_thread_writes_on_stop(self):
        exp = self.export(FakeHub([('bbs', ev(HOUR + 100))]), period_s=3600)
        exp.start()
        exp.stop(timeout=5.0)
        self.assertFalse(exp._thread.is_alive())
        self.assertEqual(len(self.read()), 1)


class TestStart(unittest.TestCase):
    def test_off_without_config(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_by_key', return_value=None):
            self.assertIsNone(ax.maybe_start(FakeHub()))

    def test_on_with_config_and_stopped_by_hub(self):
        from core.statistics.hub import StatisticsHub
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_by_key', return_value={'enabled': True}), \
                mock.patch('cfg.constant.CFG_logging_path', tmp.name):
            hub = StatisticsHub(popt_core=object(), factories=[])
        self.assertIsNotNone(hub._export)
        self.assertEqual(hub._export.path, os.path.join(tmp.name, ax.FILE_NAME))
        hub.stop(timeout=5.0)
        self.assertFalse(hub._export._thread.is_alive())


if __name__ == '__main__':
    unittest.main()
