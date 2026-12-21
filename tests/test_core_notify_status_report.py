import cli  # noqa: F401  (import order: avoids circular imports)
"""Monthly status report as a local bulletin (PRIO 54). Tk-free: statistics hub, routing engine and BBS are
stand-ins; the port config is patched. All calls MD..., all addresses RFC 5737."""
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from cfg import log_helpers
from cfg.logger_config import logger
from cfg.notify_cfg import getNew_notify_cfg, normalize_notify_cfg
from cfg.popt_config import POPT_CFG
from core import notify
from core.notify import status_report as sr
from core.notify.hub import NotifyHub
from core.statistics.types import Kpi, Table

CALL = 'MD1ABC'
PERIOD = (2026, 11)


def setUpModule():
    log_helpers.set_host_key(b'k' * 32)


def tearDownModule():
    log_helpers.set_host_key(None)


def _ts(*args):
    return time.mktime(datetime(*args).timetuple())


def sample(**over):
    data = {
        'period': PERIOD, 'note': 'Port 1 im Dezember zeitweise aus.',
        'station': {'call': CALL, 'bbs': 'MD1ABC.#XX.MD.EU', 'version': '2.127.54'},
        'ports': [{'port': 1, 'type': 'KISSSER', 'baud': 1200, 'frames': 12345, 'load': 7.25}],
        'conn': (230, 85),
        'bbs': {'mails': 311.0, 'partners': 3.0, 'queued': 4.0},
        'netrom': {'nodes': 42, 'neighbours': [('MD2NOD', 192), ('MD3NOD', 150)]},
    }
    data.update(over)
    return data


def check_text(case, text):
    for line in text.split('\n'):
        case.assertLessEqual(len(line), sr.LINE_MAX, line)
        case.assertTrue(all(' ' <= ch <= '~' for ch in line), repr(line))
    case.assertLessEqual(len(text), sr.SIZE_MAX)


class TestCalendar(unittest.TestCase):
    def test_month_range(self):
        start, end = sr.month_range(2026, 12)
        self.assertEqual(start, _ts(2026, 12, 1))
        self.assertEqual(end, _ts(2027, 1, 1))
        self.assertEqual(sr.month_range(2026, 2)[1], _ts(2026, 3, 1))

    def test_prev_month_and_due(self):
        self.assertEqual(sr.prev_month(datetime(2027, 1, 5)), (2026, 12))
        self.assertEqual(sr.prev_month(datetime(2026, 12, 1)), (2026, 11))
        self.assertFalse(sr.is_due_time(datetime(2026, 12, 1, 2, 59)))
        self.assertTrue(sr.is_due_time(datetime(2026, 12, 1, 3, 0)))
        self.assertTrue(sr.is_due_time(datetime(2026, 12, 2, 0, 0)))

    def test_bid(self):
        self.assertEqual(sr.bid('md1abc-7', PERIOD), 'PS2611MD1ABC')
        self.assertLessEqual(len(sr.bid('MD1ABCD', PERIOD)), 12)
        self.assertEqual(sr.bid('MD1ABC', (2027, 1)), 'PS2701MD1ABC')


class TestConfig(unittest.TestCase):
    def test_defaults_off(self):
        self.assertEqual(sr.normalize_report_cfg(None), {'enabled': False, 'topic': 'POPTST', 'note': ''})
        self.assertEqual(getNew_notify_cfg()['status_report'], sr.normalize_report_cfg(None))
        self.assertEqual(normalize_notify_cfg({'status_report': {'enabled': True, 'topic': 'x' * 9}})
                         ['status_report'], {'enabled': True, 'topic': 'POPTST', 'note': ''})

    def test_topic_and_note(self):
        cfg = sr.normalize_report_cfg({'enabled': True, 'topic': 'stat', 'note': 5})
        self.assertEqual(cfg, {'enabled': True, 'topic': 'STAT', 'note': ''})
        for bad in ('TOOLONG', 'A B', 'ÄÖ', ''):
            self.assertEqual(sr.normalize_report_cfg({'topic': bad})['topic'], 'POPTST', bad)
        self.assertFalse(sr.normalize_report_cfg({'enabled': 'yes'})['enabled'])

    def test_note_lines(self):
        lines = sr.note_lines('Grüße\tan alle\n\n' + '\n'.join(f'z{i}' for i in range(9)) + '\n' + 'x' * 200)
        self.assertEqual(lines[0], 'Gruesse an alle')
        self.assertEqual(len(lines), sr.NOTE_MAX_LINES)


class TestRender(unittest.TestCase):
    def test_full_report(self):
        for lang in ('DE', 'EN', 'NL', 'XX'):
            subject, text = sr.render(sample(), lang)
            check_text(self, text)
            self.assertIn('2026-11', subject)
            self.assertIn(CALL, subject)
            self.assertIn('MD1ABC.#XX.MD.EU', text)
            self.assertIn('12.345', text)
            self.assertIn('MD2NOD', text)
            self.assertIn('2.127.54', text)
        self.assertIn('FUNKPORTS', sr.render(sample(), 'DE')[1])
        self.assertIn('RADIOPOORTEN', sr.render(sample(), 'NL')[1])
        self.assertIn('RADIO PORTS', sr.render(sample(), 'XX')[1])

    def test_banner(self):
        _subject, text = sr.render(sample(), 'EN')
        self.assertTrue(text.startswith('# # ##'))
        self.assertEqual(sr.banner('MD1ABC-12345678901'), [])          # too wide: plain text
        self.assertEqual(sr.banner('MD1#'), [])
        self.assertEqual(len(sr.banner(CALL)), 5)

    def test_no_data(self):
        data = sample(ports=None, conn=None, bbs=None, netrom=None, note='')
        _subject, text = sr.render(data, 'DE')
        self.assertEqual(text.count('keine Daten'), 4)
        self.assertNotIn('HINWEIS', text)
        check_text(self, text)

    def test_size_limit(self):
        ports = [{'port': i, 'type': 'KISSTCP', 'baud': 9600, 'frames': 10 ** 9, 'load': 99.9} for i in range(100)]
        nbs = [(f'MD{i % 10}N{i:03d}', 255) for i in range(500)]
        _subject, text = sr.render(sample(ports=ports, netrom={'nodes': 500, 'neighbours': nbs}), 'EN')
        check_text(self, text)
        self.assertIn('more', text)

    def test_ip_masked_with_warning(self):
        with self.assertLogs(logger, 'WARNING') as logs:
            _subject, text = sr.render(sample(note='AXIP zu 192.0.2.17 ist aus'), 'EN')
        self.assertNotIn('192.0.2.17', text)
        self.assertNotIn('192.0.2.17', '\n'.join(logs.output))


# ---------------------------------------------------------------- stand-ins for collect()
PORT_CFGS = {
    0: {'parm_PortTyp': 'KISSSER', 'parm_baud': 1200, 'parm_PortName': 'VHF'},
    1: {'parm_PortTyp': 'AXIP', 'parm_baud': 1200, 'parm_PortName': 'AXIP 198.51.100.9',
        'parm_address': ('198.51.100.9', 10093)},
    2: {'parm_PortTyp': 'KISSTCP', 'parm_baud': 9600, 'parm_PortName': 'UHF'},
}


class FakePorts:
    @staticmethod
    def port_kind(port_id):
        return 'ip' if PORT_CFGS[int(port_id)]['parm_PortTyp'] == 'AXIP' else 'radio'


class FakeStats:
    def __init__(self):
        self.calls = []

    def get_provider(self, pid):
        return FakePorts() if pid == 'ports' else None

    def table(self, pid, tid, start, end, entity_ids=None, limit=200):
        self.calls.append((pid, tid, start, end, entity_ids))
        if tid == 'ports':
            pid_ = entity_ids[0]
            return Table('ports', [[PORT_CFGS[pid_]['parm_PortName'], 100 + pid_, 0, 0, 0, 0, 0, 1.5]])
        if tid == 'port_kinds':
            return Table('port_kinds', [['stat_kind_radio', 2, 300, 7, 3, None],
                                        ['stat_kind_ip', 1, 9999, 555, 444, None]])
        return None

    def kpis(self, start, end, provider_id=None, public_only=False):
        if provider_id != 'bbs':
            return []
        return [('bbs', Kpi('partners', 't', 2.0, 'count')), ('bbs', Kpi('mails', 't', 50.0, 'count')),
                ('bbs', Kpi('queued', 't', 1.0, 'count'))]


class FakeBeacon:
    @staticmethod
    def collect():
        return {'links': 3, 'convers': 1, 'nodes': 17, 'buffers': 0, 'runtime_s': 99.0,
                'neighbours': [('MD2NOD', 192), ('MD3NOD', None)]}


class FakeBBS:
    _own_bbs_address = 'MD1ABC.#XX.MD.EU'

    def __init__(self, ok=True):
        self.ok = ok
        self.got = []

    def queue_system_bulletin(self, topic, subject, text, bid):
        self.got.append((topic, subject, text, bid))
        return self.ok


class FakeCore:
    def __init__(self, bbs=None, stats=None, engine=None):
        self.bbs, self.stats, self.engine = bbs, stats, engine

    def get_statistics(self):
        return self.stats

    def get_bbs(self):
        return self.bbs

    def get_routing_engine(self):
        return self.engine


def full_core(bbs=None):
    engine = SimpleNamespace(node_call='MD1ABC-1', status_beacon=FakeBeacon())
    return FakeCore(bbs=bbs or FakeBBS(), stats=FakeStats(), engine=engine)


class TestCollect(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(POPT_CFG, 'get_port_CFGs', return_value=PORT_CFGS)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('core.notify.station_call', return_value=CALL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_positive_list(self):
        core = full_core()
        data = sr.collect(core, PERIOD, 'Hallo')
        self.assertEqual([p['port'] for p in data['ports']], [0, 2])           # radio only
        self.assertEqual(data['ports'][1], {'port': 2, 'type': 'KISSTCP', 'baud': 9600, 'frames': 102,
                                            'load': 1.5})
        self.assertEqual(data['conn'], (7, 3))
        self.assertEqual(data['bbs'], {'mails': 50.0, 'partners': 2.0, 'queued': 1.0})
        self.assertEqual(data['netrom']['nodes'], 17)
        self.assertEqual(data['station']['bbs'], 'MD1ABC.#XX.MD.EU')
        start, end = sr.month_range(*PERIOD)
        self.assertTrue(all(c[2:4] == (start, end) for c in core.stats.calls))

    def test_no_ip_ports_no_addresses(self):
        _subject, text = sr.render(sr.collect(full_core(), PERIOD), 'EN')
        check_text(self, text)
        for secret in ('AXIP', '198.51.100', '10093', '9999', '555', '444'):
            self.assertNotIn(secret, text)

    def test_missing_sources(self):
        data = sr.collect(FakeCore(), PERIOD)
        for name in ('ports', 'conn', 'bbs', 'netrom'):
            self.assertIsNone(data[name], name)
        engine = SimpleNamespace(node_call='', status_beacon=FakeBeacon())
        self.assertIsNone(sr.collect(FakeCore(engine=engine), PERIOD)['netrom'])     # NET/ROM off

    def test_failing_source_leaves_only_its_section(self):
        stats = FakeStats()
        stats.kpis = lambda *a, **k: 1 / 0
        data = sr.collect(FakeCore(stats=stats), PERIOD)
        self.assertIsNone(data['bbs'])
        self.assertIsNotNone(data['ports'])


class TestJob(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_notify_cfg()
        self.cfg['status_report'] = {'enabled': True, 'topic': 'POPTST', 'note': ''}
        for target, kw in ((POPT_CFG, {'get_port_CFGs': PORT_CFGS}),):
            for name, val in kw.items():
                patcher = patch.object(target, name, return_value=val)
                patcher.start()
                self.addCleanup(patcher.stop)
        patcher = patch('core.notify.station_call', return_value=CALL)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bbs = FakeBBS()
        self.core = full_core(self.bbs)

    def job(self, now):
        self.now = now
        return sr.StatusReportJob(lambda: self.cfg, self.core, self.core.get_bbs, lang=lambda: 'DE',
                                  clock=lambda: self.now, threaded=False)

    def test_off_by_default(self):
        self.cfg['status_report'] = {}
        job = self.job(_ts(2026, 12, 1, 4))
        job.tick()
        self.assertEqual(self.bbs.got, [])

    def test_once_a_month(self):
        job = self.job(_ts(2026, 12, 1, 2, 58))
        job.tick()
        self.assertEqual(self.bbs.got, [])                                  # before 03:00
        self.now = _ts(2026, 12, 1, 3, 5)
        job.tick()
        self.assertEqual(self.bbs.got, [])                                  # next check not yet
        self.now += sr.CHECK_S
        with self.assertLogs(logger, 'INFO'):
            job.tick()
        self.assertEqual(len(self.bbs.got), 1)
        topic, subject, text, bid = self.bbs.got[0]
        self.assertEqual((topic, bid), ('POPTST', 'PS2611MD1ABC'))
        self.assertIn('2026-11', subject)
        check_text(self, text)
        for _ in range(5):
            self.now += sr.CHECK_S
            job.tick()
        self.assertEqual(len(self.bbs.got), 1)
        self.now = _ts(2027, 1, 1, 3, 30)
        job.tick()
        self.assertEqual([g[3] for g in self.bbs.got], ['PS2611MD1ABC', 'PS2612MD1ABC'])

    def test_late_start_reports_previous_month(self):
        job = self.job(_ts(2026, 12, 17, 12))
        job.tick()
        self.assertEqual(self.bbs.got[0][3], 'PS2611MD1ABC')

    def test_without_bbs_one_warning_then_retry(self):
        self.core.bbs = None
        job = self.job(_ts(2026, 12, 2))
        with self.assertLogs(logger, 'WARNING') as logs:
            job.tick()
            self.now += sr.CHECK_S
            job.tick()
        self.assertEqual(len([o for o in logs.output if 'BBS not running' in o]), 1)
        self.core.bbs = self.bbs
        self.now += sr.CHECK_S
        job.tick()
        self.assertEqual(len(self.bbs.got), 1)

    def test_old_bbs_without_bulletin_function(self):
        self.core.bbs = SimpleNamespace(queue_system_pn=lambda *a: True)
        job = self.job(_ts(2026, 12, 2))
        with self.assertLogs(logger, 'WARNING') as logs:
            job.tick()
        self.assertIn('cannot take system bulletins', logs.output[0])

    def test_refused_gives_up_after_max_tries(self):
        self.bbs.ok = False
        job = self.job(_ts(2026, 12, 2))
        with self.assertLogs(logger, 'WARNING') as logs:
            for _ in range(sr.MAX_TRIES + 3):
                job.tick()
                self.now += sr.CHECK_S
        self.assertEqual(len(self.bbs.got), sr.MAX_TRIES)
        self.assertIn('given up', logs.output[-1])

    def test_threaded_run(self):
        job = sr.StatusReportJob(lambda: self.cfg, self.core, self.core.get_bbs, lang=lambda: 'EN',
                                 clock=lambda: _ts(2026, 12, 2))
        job.tick()
        job._worker.join(5)
        self.assertEqual(len(self.bbs.got), 1)


class TestHubJobs(unittest.TestCase):
    def test_jobs_ticked_and_isolated(self):
        hub = NotifyHub(lambda: getNew_notify_cfg(), clock=lambda: 100.0)
        ticks = []

        class Bad:
            def tick(self):
                raise RuntimeError('x')

        class Good:
            def tick(self):
                ticks.append(1)

        hub.add_job(Bad())
        hub.add_job(Good())
        with self.assertLogs(logger, 'ERROR'):
            hub.process()
        hub.process(final=True)
        self.assertEqual(ticks, [1])

    def test_create_notify_registers_report(self):
        class Cfg:
            @staticmethod
            def get_notify_cfg():
                return getNew_notify_cfg()

        with patch('core.notify.port_states', lambda core: {}):
            hub = notify.create_notify(Cfg, popt_core=FakeCore())
            hub_no_core = notify.create_notify(Cfg)
        notify.uninstall()
        self.assertEqual([type(j).__name__ for j in hub._jobs], ['StatusReportJob'])
        self.assertEqual(hub_no_core._jobs, [])


if __name__ == '__main__':
    unittest.main()
