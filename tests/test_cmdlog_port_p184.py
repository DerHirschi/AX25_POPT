"""PRIO 184 (rest c, agreed with DEV-Core CORE>GUI-61): the facade of the CLI command log for the window 'Command log'
(core/cmdlog_ui_port.py) - the ring since the start, the files read from their end with a byte budget and a
cursor, the filters (also 'only BBS' = cli 'BOX'), the checks of the arguments (day only as yymmdd, the file name built
by the core), only masked arguments, the event with the count of left out rows, a listener that never raises.
Tk-free; the files in a temporary folder, the real file line of cli/cli_cmd_log.py."""
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cli import cli_cmd_log
from core import cmdlog_ui_port as cp
from core.ui_port.queries import QUERIES


def conn(port=1, ch=3, own='MD1ABC', peer='MD2BBB'):
    return SimpleNamespace(port_id=port, ch_index=ch, my_call_str=own, to_call_str=peer)


def event(cmd='MH', words=(), res='ok', cli='NODE', log_args='', t=None, **kw):
    ev = cli_cmd_log.make_event(conn(**kw), cli, cmd, list(words), res, False, log_args)
    if t is not None:
        ev['time'] = t
    return ev


class FakeEvents:
    def __init__(self):
        self.sent = []

    def publish(self, kind, **data):
        self.sent.append((kind, data))


def page(**args):
    q = QUERIES['cmdlog.page']
    return q.call(None, 'test', q.check_args(args))


class Base(unittest.TestCase):
    def setUp(self):
        cp._ring.clear()
        cp._rate.update(second=0, sent=0, dropped=0)
        self.events = FakeEvents()
        self.addCleanup(cp.attach(self.events))
        self.dir = tempfile.mkdtemp(prefix='cmdlog_p184_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        folder = mock.patch.object(cp, '_folder', lambda: self.dir + os.sep)
        folder.start()
        self.addCleanup(folder.stop)

    def write_file(self, day, events):
        """ the lines as cli_cmd_log and the formatter of DEV-Logs write them """
        with open(os.path.join(self.dir, f'cmd{day}.log'), 'w', encoding='utf-8') as f:
            for ev in events:
                stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ev['time']))
                ms = int(round(ev['time'] % 1 * 1000)) % 1000
                f.write(f'{stamp}.{ms:03d} INFO     {cli_cmd_log._file_line(ev)}\n')


class TestRing(Base):
    def test_rows_newest_first_and_event(self):
        for i, cmd in enumerate(('MH', 'L', 'P')):
            cli_cmd_log.emit(event(cmd, t=1000.0 + i))
        got = page()
        self.assertEqual([r['cmd'] for r in got['rows']], ['P', 'L', 'MH'])
        self.assertFalse(got['more'])
        row = got['rows'][0]
        self.assertEqual((row['port'], row['ch'], row['own'], row['peer'], row['cli'], row['res']),
                         (1, 3, 'MD1ABC', 'MD2BBB', 'NODE', 'ok'))
        self.assertEqual([k for k, _d in self.events.sent], ['cmd_log'] * 3)
        self.assertEqual(self.events.sent[0][1]['dropped'], 0)

    def test_pages_with_before(self):
        for i in range(7):
            cli_cmd_log.emit(event(f'C{i}', t=1000.0 + i))
        first = page(limit=3)
        self.assertEqual([r['cmd'] for r in first['rows']], ['C6', 'C5', 'C4'])
        self.assertTrue(first['more'])
        second = page(limit=3, before=first['before'])
        self.assertEqual([r['cmd'] for r in second['rows']], ['C3', 'C2', 'C1'])
        last = page(limit=3, before=second['before'])
        self.assertEqual(([r['cmd'] for r in last['rows']], last['more']), (['C0'], False))

    def test_filters_only_bbs_result_text(self):
        cli_cmd_log.emit(event('LIST', cli='BOX', t=1.0))
        cli_cmd_log.emit(event('XYZ', res='unknown', cli='NODE', t=2.0))
        cli_cmd_log.emit(event('C', words=['MD5QQQ'], cli='NODE', t=3.0, peer='MD4PPP'))
        self.assertEqual([r['cmd'] for r in page(cli='box')['rows']], ['LIST'])
        self.assertEqual([r['cmd'] for r in page(res='unknown')['rows']], ['XYZ'])
        self.assertEqual([r['cmd'] for r in page(text='md5qqq')['rows']], ['C'])
        self.assertEqual([r['cmd'] for r in page(text='MD4P')['rows']], ['C'])

    def test_ring_is_bounded(self):
        with mock.patch.object(cp, '_ring', cp.collections.deque(maxlen=5)):
            for i in range(9):
                cli_cmd_log.emit(event(f'C{i}', t=float(i)))
            self.assertEqual([r['cmd'] for r in page()['rows']], ['C8', 'C7', 'C6', 'C5', 'C4'])

    def test_only_masked_arguments(self):
        cli_cmd_log.emit(event('PW', words=['geheim123'], log_args=cli_cmd_log.LOG_NONE, t=1.0))
        cli_cmd_log.emit(event('XYZ', words=['geheim123'], res='unknown', t=2.0))
        rows = page()['rows']
        self.assertNotIn('geheim123', repr(rows))
        self.assertNotIn('geheim123', repr(self.events.sent))
        self.assertEqual(rows[1]['args'], '<9 chars>')

    def test_ip_masked(self):
        ev = event('MH', t=1.0)
        ev['ip'] = '192.0.2.77'
        cli_cmd_log.emit(ev)
        self.assertNotIn('192.0.2.77', repr(page()['rows']))

    def test_event_rate_counts_left_out_rows(self):
        with mock.patch.object(cp.time, 'monotonic', lambda: 500.0):
            for i in range(cp.EVENT_RATE + 5):
                cli_cmd_log.emit(event(f'C{i}', t=float(i)))
        with mock.patch.object(cp.time, 'monotonic', lambda: 501.0):
            cli_cmd_log.emit(event('LAST', t=99.0))
        self.assertEqual(len(self.events.sent), cp.EVENT_RATE + 1)
        self.assertEqual(self.events.sent[-1][1]['dropped'], 5)
        self.assertEqual(len(page(limit=100)['rows']), cp.EVENT_RATE + 6)      # the ring has them all

    def test_listener_never_raises(self):
        with self.assertLogs(cp.logger, 'WARNING'):
            cp._on_command(None)
        cp._listener_error[0] = 0.0
        with mock.patch.object(self.events, 'publish', side_effect=RuntimeError('bus')), \
                self.assertLogs(cp.logger, 'WARNING'):
            cp._on_command(event('MH'))

    def test_detach(self):
        events = FakeEvents()
        detach = cp.attach(events)
        detach()
        cli_cmd_log.emit(event('MH'))
        self.assertEqual(events.sent, [])


class TestFiles(Base):
    def test_round_trip_of_the_real_file_line(self):
        evs = [event('MH', t=1767000000.25), event('LIST', cli='BOX', t=1767000001.5, port=0, ch=None, peer=''),
               event('XYZ', res='unknown', t=1767000002.0, port=-1, ch=None, own='', peer=''),
               event('C', words=['MD5QQQ', 'MD6RRR'], t=1767000003.0)]
        evs[1]['via'] = 'converse'
        self.write_file('261230', evs)
        got = page(day='261230')
        self.assertEqual([r['cmd'] for r in got['rows']], ['C', 'XYZ', 'LIST', 'MH'])
        c, unknown, box, mh = got['rows']
        self.assertEqual(c['args'], 'MD5QQQ MD6RRR')
        self.assertEqual((box['port'], box['ch'], box['own'], box['peer'], box['cli']), (0, None, 'MD1ABC', '', 'BOX'))
        self.assertEqual((unknown['port'], unknown['own'], unknown['res']), (-1, '', 'unknown'))
        self.assertAlmostEqual(mh['t'], 1767000000.25, places=2)
        self.assertEqual(got['days'], ['261230'])
        self.assertEqual([r['cmd'] for r in page(day='261230', cli='BOX')['rows']], ['LIST'])

    def test_broken_lines_left_out(self):
        self.write_file('261229', [event('MH', t=1767000000.0)])
        with open(os.path.join(self.dir, 'cmd261229.log'), 'a', encoding='utf-8') as f:
            f.write('nonsense\n\n2026-12-30 99:99:99.000 INFO     NODE cmd=X res=ok sysop=0\n\xff\x00 garbage\n')
        self.assertEqual([r['cmd'] for r in page(day='261229')['rows']], ['MH'])

    def test_pages_of_a_file_with_the_cursor(self):
        self.write_file('261228', [event(f'C{i}', t=1767000000.0 + i) for i in range(10)])
        seen, pos, more = [], 0, True
        while more:
            got = page(day='261228', limit=4, pos=pos)
            seen += [r['cmd'] for r in got['rows']]
            pos, more = got['pos'], got['more']
        self.assertEqual(seen, [f'C{i}' for i in range(9, -1, -1)])

    def test_read_budget_ends_a_page_and_goes_on(self):
        self.write_file('261227', [event(f'C{i}', t=1767000000.0 + i) for i in range(400)])
        with mock.patch.object(cp, 'READ_MAX_BYTES', 4096), mock.patch.object(cp, 'BLOCK', 1024):
            first = page(day='261227', limit=500)
            self.assertTrue(first['more'])
            self.assertGreater(first['pos'], 0)
            self.assertLess(len(first['rows']), 400)
            seen, pos, more = [r['cmd'] for r in first['rows']], first['pos'], True
            while more:
                got = page(day='261227', limit=500, pos=pos)
                seen += [r['cmd'] for r in got['rows']]
                pos, more = got['pos'], got['more']
        self.assertEqual(seen, [f'C{i}' for i in range(399, -1, -1)])

    def test_missing_file_is_empty(self):
        self.assertEqual(page(day='200101')['rows'], [])

    def test_days_newest_first(self):
        for day in ('261201', '261230', '250101'):
            self.write_file(day, [])
        open(os.path.join(self.dir, 'popt261230-1200.log'), 'w').close()
        self.assertEqual(cp.days(), ['261230', '261201', '250101'])


class TestArguments(Base):
    def test_refused(self):
        for args in ({'day': '../etc'}, {'day': '2612301'}, {'day': '26123'}, {'day': '26-12-'},
                     {'limit': 0}, {'limit': cp.LIMIT_MAX + 1}, {'res': 'maybe'}, {'text': 'x' * (cp.TEXT_MAX + 1)},
                     {'before': -1.0}, {'pos': -1}, {'cli': 'X' * 17}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                page(**args)

    def test_wrong_types_refused(self):
        from core.ui_port.commands import CommandRefused
        for args in ({'day': 261230}, {'limit': '5'}, {'text': ['MH']}, {'before': 'x'}):
            with self.subTest(args=args), self.assertRaises((CommandRefused, ValueError, TypeError)):
                page(**args)

    def test_symlink_out_refused(self):
        outside = tempfile.mkdtemp(prefix='cmdlog_out_')
        self.addCleanup(shutil.rmtree, outside, True)
        with open(os.path.join(outside, 'x.log'), 'w') as f:
            f.write('2026-12-30 10:00:00.000 INFO     NODE cmd=SECRET res=ok sysop=0\n')
        try:
            os.symlink(os.path.join(outside, 'x.log'), os.path.join(self.dir, 'cmd261226.log'))
        except (OSError, NotImplementedError):
            self.skipTest('no symlinks here')
        with self.assertRaises(ValueError):
            page(day='261226')

    def test_registered_for_admins(self):
        q = QUERIES['cmdlog.page']
        self.assertEqual(q.role, 'admin')
        self.assertTrue(q.slow)
        from core.ui_port import events, roles
        self.assertEqual(events.KINDS['cmd_log'], ('row', 'dropped'))
        self.assertEqual(roles.KIND_ROLE['cmd_log'], 'admin')
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.cmdlog_ui_port', AREA_MODULES)



from ui_port_area_check import AreaContract  # noqa: E402  (after the tests above: the contract of the area)


class TestCmdlogAreaContract(AreaContract, unittest.TestCase):
    """ tests/ui_port_area_check.py: names, roles, docs, local_only, plain and wire answers """
    MODULE = 'core.cmdlog_ui_port'
    AREA = 'cmdlog'
    SAMPLE_ARGS = {}


if __name__ == '__main__':
    unittest.main()
