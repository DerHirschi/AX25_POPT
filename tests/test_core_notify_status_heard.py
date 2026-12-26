import cli  # noqa: F401  (import order: avoids circular imports)
"""Monthly status report H2: stations heard on radio ports in the report month (count only).
Source: statistics table ports/port_kinds, radio row, column 'stations heard' (DEV-Statistik f3dfa7db):
None when the MH day masks do not cover the month - the report then says 'no data', never 0."""
import unittest
from unittest.mock import patch

from cfg.popt_config import POPT_CFG
from core.notify import status_block as sb
from core.notify import status_report as sr
from core.statistics.types import Table
from test_core_notify_status_report import PERIOD, PORT_CFGS, CALL, FakeStats, full_core, sample, check_text

NOW = 1796000000.0


class HeardStats(FakeStats):
    def __init__(self, radio_heard, ip_heard=444):
        super().__init__()
        self.radio_heard, self.ip_heard = radio_heard, ip_heard

    def table(self, pid, tid, start, end, entity_ids=None, limit=200):
        if tid == 'port_kinds':
            self.calls.append((pid, tid, start, end, entity_ids))
            return Table('port_kinds', [['stat_kind_radio', 2, 300, 7, 3, self.radio_heard],
                                        ['stat_kind_ip', 1, 9999, 555, 444, self.ip_heard]])
        return super().table(pid, tid, start, end, entity_ids, limit)


def core_with(radio_heard):
    core = full_core()
    core.stats = HeardStats(radio_heard)
    return core


class TestCollectHeard(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(POPT_CFG, 'get_port_CFGs', return_value=PORT_CFGS)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('core.notify.station_call', return_value=CALL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_radio_row_of_the_month(self):
        core = core_with(57)
        self.assertEqual(sr.collect(core, PERIOD)['heard'], 57)
        start, end = sr.month_range(*PERIOD)
        self.assertIn(('ports', 'port_kinds', start, end, None), core.stats.calls)

    def test_unknown_stays_none_zero_stays_zero(self):
        self.assertIsNone(sr.collect(core_with(None), PERIOD)['heard'])
        self.assertEqual(sr.collect(core_with(0), PERIOD)['heard'], 0)

    def test_old_table_without_column(self):
        core = full_core()          # FakeStats of the report tests: radio row with None
        self.assertIsNone(sr.collect(core, PERIOD)['heard'])

    def test_no_statistics(self):
        self.assertIsNone(sr.collect_heard(object(), 0.0, 1.0))


class TestRenderHeard(unittest.TestCase):
    def _lines(self, lang='DE', **over):
        _subject, text = sr.render(sample(**over), lang, now=NOW)
        check_text(self, text)
        return text.split('\n')

    def test_count_in_the_connects_section(self):
        lines = self._lines(heard=57)
        idx = lines.index('CONNECTS (Funkports)')
        self.assertIn('  Stationen gehoert       57', lines[idx:idx + 8])
        # same right edge as the connect lines
        out_line = next(ln for ln in lines[idx:] if ln.strip().startswith('aus'))
        self.assertEqual(len(out_line), len('  Stationen gehoert       57'))

    def test_unknown_says_no_data(self):
        lines = self._lines(heard=None)
        self.assertIn('  Stationen gehoert keine Daten', lines)
        self.assertFalse(any('gehoert' in ln and ln.rstrip().endswith(' 0') for ln in lines))

    def test_nothing_known_heard_line_too(self):
        """ R68 (KOORDINATION, user): the heard line is never left out - before, it was when connects had no data """
        lines = self._lines(conn=None, heard=None)
        idx = lines.index('CONNECTS (Funkports)')
        self.assertEqual(lines[idx + 2:idx + 4], ['  keine Daten', '  Stationen gehoert keine Daten'])

    def test_languages(self):
        self.assertIn('  Stations heard          57', self._lines('EN', heard=57))
        self.assertIn('  Stations gehoord        57', self._lines('NL', heard=57))


class TestBlockHeard(unittest.TestCase):
    def test_key_with_count(self):
        status, values = sb.parse_block(sb.build_block(sample(heard=57), NOW))
        self.assertEqual(status, 'ok')
        self.assertEqual(values['heard'], '57')

    def test_left_out_when_unknown(self):
        status, values = sb.parse_block(sb.build_block(sample(heard=None), NOW))
        self.assertEqual(status, 'ok')
        self.assertNotIn('heard', values)
        status, values = sb.parse_block(sb.build_block(sample(), NOW))      # old data without the key
        self.assertNotIn('heard', values)

    def test_zero_is_a_value(self):
        _status, values = sb.parse_block(sb.build_block(sample(heard=0), NOW))
        self.assertEqual(values['heard'], '0')


if __name__ == '__main__':
    unittest.main()
