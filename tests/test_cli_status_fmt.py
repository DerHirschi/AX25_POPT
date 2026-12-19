"""
Tests for cli/cli_status_fmt.py (ASCII building blocks of STATUS / FWDINFO STATUS / STAT).
No PoPT start, no network; call signs and numbers are invented (B-0041).
"""
import time
import unittest

from cli import cli_status_fmt as F

METRIC   = {'unit_system': 'metric'}
IMPERIAL = {'unit_system': 'imperial'}


def _is_ascii_line(line):
    return len(line) <= F.LINE_WIDTH and all(' ' <= c <= '~' for c in line)


class TestSymbols(unittest.TestCase):

    def test_symbols_ascii_and_unique(self):
        values = list(F.SYM.values())
        self.assertEqual(len(values), len(set(values)), 'one meaning per symbol')
        for v in values:
            self.assertTrue(_is_ascii_line(v))

    def test_agreed_symbols(self):
        self.assertEqual([F.sym(k) for k in ('ok', 'degraded', 'error', 'off')], ['on', '~', '!!', 'off'])
        self.assertEqual([F.sym(k) for k in ('out', 'in', 'through', 'send', 'recv')],
                         ['==>', '<==', '<=>', '>>', '<<'])
        self.assertEqual(F.sym('unknown'), '?')
        self.assertEqual(F.digi('MD1NOD-2'), '-> (DIGI MD1NOD-2) ->')
        self.assertEqual(F.severity_prefix('alarm'), '!! ')
        self.assertEqual(F.severity_prefix('warn'), '! ')
        self.assertEqual(F.severity_prefix('info'), '')


class TestNumbers(unittest.TestCase):

    def test_bytes(self):
        self.assertEqual(F.fmt_bytes(840), '840')
        self.assertEqual(F.fmt_bytes(3277), '3.2k')
        self.assertEqual(F.fmt_bytes(12 * 1024), '12k')
        self.assertEqual(F.fmt_bytes(1153434), '1.1M')
        self.assertEqual(F.fmt_rate(3277), '3.2k/s')
        for bad in (None, -1, 'x', float('nan'), True):
            self.assertEqual(F.fmt_bytes(bad), '-')

    def test_pct_delta_ms_count(self):
        self.assertEqual(F.fmt_pct(31.4), '31%')
        self.assertEqual(F.fmt_delta(12.2), '+12%')
        self.assertEqual(F.fmt_delta(-3), '-3%')
        self.assertEqual(F.fmt_delta(0), '+0%')
        self.assertEqual(F.fmt_ms(840.4), '840ms')
        self.assertEqual(F.fmt_count(5), '5')
        self.assertEqual(F.fmt_count(1.25), '1.2')
        self.assertEqual(F.fmt_pct(None), '-')

    def test_age_uptime_clock(self):
        self.assertEqual([F.fmt_age(s) for s in (4, 12 * 60, 3 * 3600, 2 * 86400)], ['4s', '12m', '3h', '2d'])
        self.assertEqual(F.fmt_uptime(3 * 86400 + 4 * 3600 + 120), '3d04h')
        self.assertEqual(F.fmt_uptime(4 * 3600 + 12 * 60), '4h12m')
        self.assertEqual(F.fmt_uptime(12 * 60), '12m')
        ts = time.mktime((2026, 12, 19, 12, 31, 5, 0, 0, -1))
        self.assertEqual(F.fmt_clock(ts), '12:31')
        self.assertEqual(F.fmt_clock(None), '-')
        self.assertEqual(F.fmt_age(-1), '-')

    def test_bar(self):
        self.assertEqual(F.bar(31), '[###.......]')
        self.assertEqual(F.bar(0), '[..........]')
        self.assertEqual(F.bar(250), '[##########]')
        self.assertEqual(F.bar(None), '-')

    def test_value_by_unit_metric_imperial(self):
        self.assertEqual(F.fmt_value(2048, 'bytes'), '2.0k')
        self.assertEqual(F.fmt_value(64, 'percent'), '64%')
        self.assertEqual(F.fmt_value(7, 'count'), '7')
        self.assertEqual(F.fmt_value(None, 'distance', METRIC), '-')
        self.assertEqual(F.fmt_value(100, 'distance', METRIC), '100km')
        self.assertEqual(F.fmt_value(100, 'distance', IMPERIAL), '62mi')
        temp = F.fmt_value(21.5, 'temperature', METRIC)
        self.assertEqual(temp, '21.5C')
        self.assertTrue(F.fmt_value(21.5, 'temperature', IMPERIAL).endswith('F'))
        for unit in ('pressure', 'wind', 'rain', 'speed', 'altitude'):
            for cfg in (METRIC, IMPERIAL):
                self.assertTrue(_is_ascii_line(F.fmt_value(12.3, unit, cfg)), unit)


class TestRightsAndTables(unittest.TestCase):

    def test_visible(self):
        rows = [{'call': 'MD2ABC'}, {'call': 'telnet', 'sysop_only': True}]
        self.assertEqual(len(F.filter_visible(rows, sysop=True)), 2)
        self.assertEqual(F.filter_visible(rows, sysop=False), [{'call': 'MD2ABC'}])
        self.assertFalse(F.visible(F.Column('RTT', 5, sysop_only=True), sysop=False))

    def test_table_drops_sysop_columns_without_gap(self):
        cols = [F.Column('Ch', 2, '>'), F.Column('Call', 9), F.Column('Bytes', 5, sysop_only=True),
                F.Column('Use', 4)]
        rows = [(1, 'MD2ABC', '3.2k', 'QSO')]
        self.assertEqual(F.table(cols, rows, sysop=True), ['Ch Call      Bytes Use', ' 1 MD2ABC    3.2k  QSO'])
        self.assertEqual(F.table(cols, rows, sysop=False), ['Ch Call      Use', ' 1 MD2ABC    QSO'])

    def test_table_clips_cells_and_lines(self):
        cols = [F.Column('Call', 6), F.Column('Text', 100)]
        lines = F.table(cols, [('MD1NOD-15', 'x' * 200 + 'ä')])
        self.assertTrue(lines[1].startswith('MD1NOD '))
        for line in lines:
            self.assertTrue(_is_ascii_line(line))

    def test_header_limit_text(self):
        head = F.header_line('NODE MD1NOD-1 (NOD)', '12:31')
        self.assertEqual(len(head), F.LINE_WIDTH)
        self.assertTrue(head.endswith(' 12:31'))
        self.assertEqual(F.limit(['a', 'b', 'c'], 2, 'STATUS ALL'), ['a', 'b', '+1 more (STATUS ALL)'])
        self.assertEqual(F.limit(['a'], 2), ['a'])
        self.assertEqual(F.not_available('BBS'), 'BBS: not available')
        self.assertEqual(F.to_text(['a', 'b°']), 'a\rb?\r')


if __name__ == '__main__':
    unittest.main()
