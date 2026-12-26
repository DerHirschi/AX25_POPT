"""R68 (KOORDINATION, user preview of a past month): the monthly report says 'no data' where it has none, and why.
  a) a radio port without any statistics row in the month: 'no data' in its line, never 'Frames 0'; the machine
     block leaves frames and load empty (spec popt_status_block.txt: empty = unknown);
  b) a month before the uptime journal began: 'no data (recorded since <day>)';
  c) 'stations heard': always a line - before, it was left out when connects had no data either; for a month
     before the MH day masks began 'no data (recorded since <first whole day>)'.
Counter check: on the old status_report.py/uptime.py/status_block.py test_port_without_rows_no_data,
test_block_port_unknown, test_uptime_before_journal, test_heard_line_always and test_heard_since fail.
Made up: MD1ABC, port 0 KISSTCP."""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import tempfile
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

from cfg.popt_config import POPT_CFG
from core.notify import status_report as sr
from core.notify.status_block import build_block
from core.notify.uptime import UptimeJournal
from core.statistics.types import Table

CALL = 'MD1ABC'
PERIOD = (2026, 11)
PORT_CFGS = {0: {'parm_PortTyp': 'KISSTCP', 'parm_baud': 9600}, 1: {'parm_PortTyp': 'KISSTCP', 'parm_baud': 1200}}


class Prov:
    id = 'ports'

    def port_kind(self, port_id):
        return 'radio'


class Stats:
    def __init__(self, rows_by_port):
        self.rows = rows_by_port

    def get_provider(self, pid):
        return Prov() if pid == 'ports' else None

    def table(self, pid, tid, start, end, entity_ids=None, limit=200):
        if tid == 'ports':
            row = self.rows.get(entity_ids[0])
            return Table('ports', [row] if row else [])
        if tid == 'port_kinds':
            return Table('port_kinds', [['stat_kind_radio', 1, 0, None, None, None]])
        return None

    def kpis(self, *a, **k):
        return []


def core(rows_by_port, since=None):
    mh = SimpleNamespace(heard_days_since=since)
    return SimpleNamespace(get_statistics=lambda: Stats(rows_by_port), get_mh=lambda: mh)


def data(**over):
    base = {'period': PERIOD, 'note': '', 'station': {'call': CALL, 'bbs': '', 'version': '2.127.0'}}
    base.update(over)
    return base


def section(text, title):
    lines = text.split('\n')
    i = lines.index(title)
    out = []
    for line in lines[i + 2:]:
        if not line.strip():
            break
        out.append(line.strip())
    return out


class Base(unittest.TestCase):
    def setUp(self):
        for target in (patch.object(POPT_CFG, 'get_port_CFGs', return_value=PORT_CFGS),
                       patch('core.notify.station_call', return_value=CALL)):
            target.start()
            self.addCleanup(target.stop)


class TestPortsNoData(Base):
    def test_port_without_rows_no_data(self):
        c = core({1: ['1', 500, 1, 1, 1, 1, 0, 2.5]})
        ports = sr.collect_ports(c, *sr.month_range(*PERIOD))
        self.assertEqual([(p['port'], p['frames'], p['load']) for p in ports], [(0, None, None), (1, 500, 2.5)])
        _s, text = sr.render(data(ports=ports), 'DE', block=False)
        lines = section(text, 'FUNKPORTS')
        self.assertTrue(any(line.startswith('0  KISSTCP') and line.endswith('keine Daten') for line in lines), lines)
        self.assertTrue(any(line.startswith('1  KISSTCP') and ' 500 ' in line for line in lines), lines)

    def test_port_with_zero_frames_row_is_zero(self):
        ports = sr.collect_ports(core({0: ['0', 0, 0, 0, 0, 0, 0, 0.0]}), *sr.month_range(*PERIOD))
        self.assertEqual(ports[0]['frames'], 0)

    def test_block_port_unknown(self):
        block = build_block(data(ports=[{'port': 0, 'type': 'KISSTCP', 'baud': 9600, 'frames': None, 'load': None},
                                        {'port': 1, 'type': 'KISSTCP', 'baud': 1200, 'frames': 5, 'load': 1.0}]),
                            now=0)
        lines = block.split('\n')
        self.assertIn('port.0=KISSTCP,9600,,', lines)          # frames and load unknown, not 0
        self.assertIn('port.1=KISSTCP,1200,5,1', lines)


class TestUptimeSince(Base):
    def test_uptime_before_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = datetime(2026, 12, 23, 18, 0).timestamp()
            j = UptimeJournal(path=os.path.join(tmp, 'u.json'), clock=lambda: first)
            j.tick(first)
            self.assertEqual(j.since(), '2026-12-23')
            d = sr.collect(SimpleNamespace(), PERIOD, journal=j, now=first + 60)
        self.assertIsNone(d['uptime'])
        self.assertEqual(d['uptime_since'], '2026-12-23')
        _s, text = sr.render(d, 'DE', block=False)
        self.assertEqual(section(text, 'LAUFZEIT'), ['keine Daten (erfasst seit 2026-12-23)'])
        _s, text = sr.render(d, 'EN', block=False)
        self.assertIn('no data (recorded since 2026-12-23)', text)

    def test_empty_journal_plain_no_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = UptimeJournal(path=os.path.join(tmp, 'u.json'))
            self.assertEqual(j.since(), '')
            d = sr.collect(SimpleNamespace(), PERIOD, journal=j)
        _s, text = sr.render(d, 'DE', block=False)
        self.assertEqual(section(text, 'LAUFZEIT'), ['keine Daten'])


class TestHeard(Base):
    def test_heard_line_always(self):
        _s, text = sr.render(data(conn=None, heard=None), 'DE', block=False)
        self.assertIn('keine Daten', [ln for ln in text.split('\n') if 'Stationen gehoert' in ln][0])

    def test_heard_since(self):
        since = date(2026, 12, 21).toordinal()
        self.assertEqual(sr.heard_since(core({}, since)), '2026-12-22')
        _s, text = sr.render(data(conn=(3, 4), heard=None, heard_since='2026-12-22'), 'DE', block=False)
        line = [ln for ln in text.split('\n') if 'Stationen gehoert' in ln][0]
        self.assertEqual(line, '  Stationen gehoert keine Daten (erfasst seit 2026-12-22)')

    def test_heard_since_unknown(self):
        for mh in (SimpleNamespace(), SimpleNamespace(heard_days_since=None), SimpleNamespace(heard_days_since='x')):
            with self.subTest(mh=mh):
                self.assertEqual(sr.heard_since(SimpleNamespace(get_mh=lambda mh=mh: mh)), '')
        self.assertEqual(sr.heard_since(SimpleNamespace()), '')
        self.assertEqual(sr.heard_since(SimpleNamespace(get_mh=lambda: None)), '')

    def test_heard_since_over_get_mh(self):
        """ R68 (test_core_get_mh_usage): the MH comes from get_mh(), never from the get_MH property """
        class Core:
            @property
            def get_MH(self):
                raise AssertionError('get_MH read')

            def get_mh(self):
                return SimpleNamespace(heard_days_since=date(2026, 12, 21).toordinal())
        self.assertEqual(sr.heard_since(Core()), '2026-12-22')

    def test_heard_number_unchanged(self):
        _s, text = sr.render(data(conn=(3, 4), heard=12), 'DE', block=False)
        line = [ln for ln in text.split('\n') if 'Stationen gehoert' in ln][0]
        self.assertTrue(line.endswith(' 12'), line)

    def test_lines_short_ascii(self):
        d = data(conn=None, heard=None, heard_since='2026-12-22', uptime=None, uptime_since='2026-12-23',
                 ports=[{'port': 0, 'type': 'KISSTCP', 'baud': 9600, 'frames': None, 'load': None, 'tx': None}])
        for lang in sr._TXT:
            with self.subTest(lang=lang):
                _s, text = sr.render(d, lang)
                text.encode('ascii')
                self.assertTrue(all(len(ln) <= sr.LINE_MAX for ln in text.split('\n')))
                self.assertNotIn('None', text.split('POPT-STATUS')[0])


if __name__ == '__main__':
    unittest.main()
