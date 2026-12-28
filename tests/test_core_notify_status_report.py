import cli  # noqa: F401  (import order: avoids circular imports)
"""Monthly status report as a local bulletin (PRIO 54). Tk-free: statistics hub, routing engine and BBS are
stand-ins; the port config is patched. All calls MD..., all addresses RFC 5737."""
import json
import os
import tempfile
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
from core.notify.uptime import UptimeJournal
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
        'uptime': {'pct': 99.2, 'down_s': 5 * 3600 + 46 * 60, 'complete': True, 'since': '2026-10-01'},
        'state': {'ports': (2, 3), 'bbs': True, 'netrom': True},
        'routes': [('MD4NOD', 'NODE4', 'MD2NOD', 210), ('MD5NOD', '', 'MD3NOD', 340)],
        'forward': [('MD2BBS', 210, 150, 900, 40, 3)],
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
        self.assertEqual(sr.normalize_report_cfg(None), {'enabled': False, 'topic': 'POPTST', 'note': '', 'dist': '', 'interval': 'monthly'})
        self.assertEqual(getNew_notify_cfg()['status_report'], sr.normalize_report_cfg(None))
        self.assertEqual(normalize_notify_cfg({'status_report': {'enabled': True, 'topic': 'x' * 9}})
                         ['status_report'], {'enabled': True, 'topic': 'POPTST', 'note': '', 'dist': '', 'interval': 'monthly'})

    def test_topic_and_note(self):
        cfg = sr.normalize_report_cfg({'enabled': True, 'topic': 'stat', 'note': 5})
        self.assertEqual(cfg, {'enabled': True, 'topic': 'STAT', 'note': '', 'dist': '', 'interval': 'monthly'})
        for bad in ('TOOLONG', 'A B', 'ÄÖ', ''):
            self.assertEqual(sr.normalize_report_cfg({'topic': bad})['topic'], 'POPTST', bad)
        self.assertFalse(sr.normalize_report_cfg({'enabled': 'yes'})['enabled'])

    def test_dist(self):
        self.assertEqual(sr.normalize_report_cfg({'dist': ' dl#by '})['dist'], 'DL#BY')
        for bad in ('TOOLONG', 'D L', 'DL!', 'ÄÖ', None, 5):
            self.assertEqual(sr.normalize_report_cfg({'dist': bad})['dist'], '', bad)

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
            self.assertIn('99.2 %', text)
            self.assertIn('5 h 46 min', text)
            self.assertIn('2 / 3', text)
            self.assertIn('NODE4', text)
            self.assertIn('210/150', text)
        self.assertIn('FUNKPORTS', sr.render(sample(), 'DE')[1])
        self.assertIn('RADIOPOORTEN', sr.render(sample(), 'NL')[1])
        self.assertIn('RADIO PORTS', sr.render(sample(), 'XX')[1])

    def test_footer_names_the_distributor(self):
        self.assertIn('Lokales Bulletin', sr.render(sample(), 'DE')[1])
        text = sr.render(sample(dist='DL'), 'DE')[1]
        self.assertIn('Bulletin an den Verteiler DL.', text)
        self.assertNotIn('Lokales Bulletin', text)

    def test_banner(self):
        _subject, text = sr.render(sample(), 'EN')
        self.assertTrue(text.startswith('# # ##'))
        self.assertEqual(sr.banner('MD1ABC-12345678901'), [])          # too wide: plain text
        self.assertEqual(sr.banner('MD1#'), [])
        self.assertEqual(len(sr.banner(CALL)), 5)

    def test_no_data(self):
        data = sample(ports=None, conn=None, bbs=None, netrom=None, note='', uptime=None, state=None, routes=None,
                      forward=None)
        _subject, text = sr.render(data, 'DE')
        self.assertEqual(text.count('keine Daten'), 7)        # R68: the heard line too
        self.assertNotIn('FORWARD', text)
        self.assertNotIn('HINWEIS', text)
        check_text(self, text)

    def test_size_limit(self):
        ports = [{'port': i, 'type': 'KISSTCP', 'baud': 9600, 'frames': 10 ** 9, 'load': 99.9} for i in range(100)]
        nbs = [(f'MD{i % 10}N{i:03d}', 255) for i in range(500)]
        routes = [(f'MD{i % 10}R{i:03d}', 'ALIAS', 'MD2NOD', 999) for i in range(500)]
        fwd = [(f'MD{i % 10}B{i:03d}', 10 ** 6, 10 ** 6, 10 ** 6, 10 ** 6, 10 ** 4) for i in range(50)]
        _subject, text = sr.render(sample(ports=ports, netrom={'nodes': 500, 'neighbours': nbs}, routes=routes,
                                          forward=fwd), 'EN')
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
        if pid == 'bbs' and tid == 'mails':
            return Table('mails', [['MD2BBS', 210, 900, 150, 40, 0, 0, 0, 0, 0, 0]])
        if pid == 'bbs' and tid == 'links':
            return Table('links', [['MD2BBS', 'B1', 'x', 3, 9, 0, 0, 0, 0]])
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


class FakePeer:
    def __init__(self, call, internal=False, hidden=False):
        self.call, self.internal, self.hidden = call, internal, hidden


class FakeRoutingDB:
    def __init__(self):
        mk = lambda call, alias: SimpleNamespace(call=call, alias=alias, hidden=alias.startswith('#'))  # noqa: E731
        self.nodes = {'MD4NOD': mk('MD4NOD', 'NODE4'), 'MD5NOD': mk('MD5NOD', ''), 'MD6NOD': mk('MD6NOD', '#HID'),
                      'MD7NOD': mk('MD7NOD', 'INT'), 'MD8NOD': mk('MD8NOD', 'DEAD')}
        self.best = {'MD4NOD': (300, FakePeer('MD2NOD')), 'MD5NOD': (120, FakePeer('MD3NOD')),
                     'MD6NOD': (100, FakePeer('MD2NOD')), 'MD7NOD': (100, FakePeer('MD1ABC-2', internal=True)),
                     'MD8NOD': (0, None)}

    def find_best(self, call):
        return self.best[call]


class FakeBBS:
    _own_bbs_address = 'MD1ABC.#XX.MD.EU'

    def __init__(self, ok=True):
        self.ok = ok
        self.got = []
        self.dists = []

    def queue_system_bulletin(self, topic, subject, text, bid, dist=''):
        self.got.append((topic, subject, text, bid))
        self.dists.append(dist)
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
    engine = SimpleNamespace(node_call='MD1ABC-1', status_beacon=FakeBeacon(), db=FakeRoutingDB())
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
                                            'load': 1.5, 'tx': None})       # H2: no port_tx here
        self.assertEqual(data['conn'], (7, 3))
        self.assertEqual(data['bbs'], {'mails': 50.0, 'partners': 2.0, 'queued': 1.0})
        self.assertEqual(data['netrom']['nodes'], 17)
        self.assertEqual(data['station']['bbs'], 'MD1ABC.#XX.MD.EU')
        self.assertEqual(data['routes'], [('MD5NOD', '', 'MD3NOD', 120), ('MD4NOD', 'NODE4', 'MD2NOD', 300)])
        self.assertEqual(data['forward'], [('MD2BBS', 210, 150, 900, 40, 3)])
        start, end = sr.month_range(*PERIOD)
        self.assertTrue(all(c[2:4] == (start, end) for c in core.stats.calls if c[0] == 'ports'))

    def test_state_now(self):
        with patch('core.notify.port_states', return_value={0: True, 1: True, 2: False}):
            state = sr.collect(full_core(), PERIOD)['state']
        self.assertEqual(state, {'ports': (1, 2), 'bbs': True, 'netrom': True})     # AXIP port 1 not counted

    def test_no_ip_ports_no_addresses(self):
        with patch('core.notify.port_states', return_value={0: True, 1: True, 2: True}):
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


class TestUptimeJournal(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, 'sub', 'notify_uptime.json')
        os.mkdir(os.path.dirname(self.path))        # the journal never creates its folder (CORE>PLAN-HEADLESS-20)
        self.now = _ts(2026, 11, 1)

    def journal(self):
        return UptimeJournal(self.path, clock=lambda: self.now)

    def run_for(self, journal, seconds, step=600):
        end = self.now + seconds
        while self.now < end:
            journal.tick()
            self.now += step
        journal.tick()

    def test_full_month_with_a_crash(self):
        start, end = sr.month_range(2026, 11)
        self.now = start - 3600
        first = self.journal()
        self.run_for(first, 10 * 86400 + 3600)          # ... then crash: no close()
        self.now += 6 * 3600                            # 6 h down
        second = self.journal()                         # new run reads the file
        self.run_for(second, end - self.now + 600)
        second.close()
        up = second.uptime(start, end, now=end + 3600)
        self.assertTrue(up['complete'])
        self.assertAlmostEqual(up['down_s'], 6 * 3600 + 600, delta=600)
        self.assertGreater(up['pct'], 99.0)
        with open(self.path) as fh:
            data = json.load(fh)
        self.assertEqual(set(data), {'version', 'runs'})            # nothing else in the file
        self.assertEqual(len(data['runs']), 2)

    def test_first_month_partial_and_no_data(self):
        start, end = sr.month_range(2026, 11)
        self.now = _ts(2026, 11, 20)
        journal = self.journal()
        self.assertIsNone(journal.uptime(start, end))
        self.run_for(journal, 86400)
        up = journal.uptime(start, end, now=end)
        self.assertFalse(up['complete'])
        self.assertEqual(up['since'], '2026-11-20')
        self.assertIsNone(journal.uptime(*sr.month_range(2026, 10), now=end))

    def test_broken_file_and_unwritable(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, 'w') as fh:
            fh.write('{broken')
        with self.assertLogs(logger, 'WARNING'):
            journal = self.journal()
            journal.tick()
        self.assertEqual(len(journal._runs), 1)
        bad = UptimeJournal(os.path.join(self.path, 'x', 'y.json'), clock=lambda: self.now)
        with self.assertLogs(logger, 'WARNING') as logs:
            bad.tick()
            self.now += 600
            bad.tick()
        self.assertEqual(len([o for o in logs.output if 'not written' in o]), 1)   # once until it works again

    def test_old_runs_dropped(self):
        journal = self.journal()
        journal.tick()
        journal.close()
        self.now += 500 * 86400
        later = self.journal()
        later.tick()
        self.assertEqual(len(later._runs), 1)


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

    def test_distributor_only_when_set(self):
        job = self.job(_ts(2026, 12, 2))
        job.tick()
        self.assertEqual(self.bbs.dists, [''])
        self.cfg['status_report']['dist'] = 'dl'
        self.now = _ts(2027, 1, 2)
        job.tick()
        self.assertEqual(self.bbs.dists, ['', 'DL'])
        self.assertIn('Verteiler DL', self.bbs.got[1][2])

    def test_old_bbs_without_distributor(self):
        self.cfg['status_report']['dist'] = 'DL'
        self.core.bbs = SimpleNamespace(queue_system_bulletin=lambda topic, subject, text, bid: True)
        job = self.job(_ts(2026, 12, 2))
        with self.assertLogs(logger, 'WARNING') as logs:
            job.tick()
        self.assertIn('cannot send to a distributor', logs.output[0])
        self.assertIsNone(job._done)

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

    def test_bbs_error_counts_as_try_and_gives_up(self):
        """ CLEANUP>R39: an error of the BBS (not TypeError) neither kills the worker nor repeats all month """
        def broken(topic, subject, text, bid):
            raise RuntimeError('db locked')
        self.core.bbs = SimpleNamespace(queue_system_bulletin=broken)
        job = self.job(_ts(2026, 12, 2))
        with self.assertLogs(logger, 'WARNING') as logs:
            for _ in range(sr.MAX_TRIES + 3):
                job.tick()
                self.now += sr.CHECK_S
        self.assertEqual(len([o for o in logs.output if 'not handed to the BBS' in o]), sr.MAX_TRIES)
        self.assertIn('given up', logs.output[-1])
        self.assertNotIn('distributor', ''.join(logs.output))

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
        self.assertEqual([type(j).__name__ for j in hub._jobs], ['UptimeJournal', 'StatusReportJob'])
        self.assertIs(hub._jobs[1]._journal, hub._jobs[0])
        self.assertEqual(hub_no_core._jobs, [])


if __name__ == '__main__':
    unittest.main()
