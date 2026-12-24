import cli  # noqa: F401  (import order: avoids circular imports)
"""Monthly status report H2 part 2: own TX share per radio port (column 'TX %', key tx.<n>).
Source: statistics table ports/port_tx (DEV-Statistik 04de781f): [port, tx_frames, tx_bytes, tx_pct], one row per
radio port; tx_pct None without full TX data for the month - the report then shows '-', never 0."""
import unittest
from unittest.mock import patch

from cfg.popt_config import POPT_CFG
from core.notify import status_block as sb
from core.notify import status_report as sr
from core.statistics.types import Table
from test_core_notify_status_report import PERIOD, PORT_CFGS, CALL, FakeStats, full_core, sample, check_text

NOW = 1796000000.0


class TxStats(FakeStats):
    def __init__(self, tx_by_port, broken=False):
        super().__init__()
        self.tx_by_port, self.broken = tx_by_port, broken

    def table(self, pid, tid, start, end, entity_ids=None, limit=200):
        if tid == 'port_tx':
            self.calls.append((pid, tid, start, end, entity_ids))
            if self.broken:
                raise KeyError('port_tx')
            port_id = entity_ids[0]
            if port_id not in self.tx_by_port:
                return Table('port_tx', [])
            return Table('port_tx', [[PORT_CFGS[port_id]['parm_PortName'], 10, 1000, self.tx_by_port[port_id]]])
        return super().table(pid, tid, start, end, entity_ids, limit)


def core_with(tx_by_port, broken=False):
    core = full_core()
    core.stats = TxStats(tx_by_port, broken)
    return core


class TestCollectTx(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(POPT_CFG, 'get_port_CFGs', return_value=PORT_CFGS)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('core.notify.station_call', return_value=CALL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tx_per_radio_port(self):
        core = core_with({0: 3.14, 2: None})
        ports = sr.collect(core, PERIOD)['ports']
        self.assertEqual([(p['port'], p['tx']) for p in ports], [(0, 3.14), (2, None)])
        start, end = sr.month_range(*PERIOD)
        asked = [c for c in core.stats.calls if c[1] == 'port_tx']
        self.assertEqual(asked, [('ports', 'port_tx', start, end, [0]), ('ports', 'port_tx', start, end, [2])])

    def test_zero_stays_zero(self):
        ports = sr.collect(core_with({0: 0.0, 2: 0.0}), PERIOD)['ports']
        self.assertEqual([p['tx'] for p in ports], [0.0, 0.0])

    def test_no_row_or_no_table(self):
        self.assertEqual([p['tx'] for p in sr.collect(core_with({}), PERIOD)['ports']], [None, None])
        ports = sr.collect(core_with({}, broken=True), PERIOD)['ports']
        self.assertEqual([p['tx'] for p in ports], [None, None])       # the ports section stays
        self.assertEqual([p['frames'] for p in ports], [100, 102])
        ports = sr.collect(full_core(), PERIOD)['ports']               # statistics without port_tx (None)
        self.assertEqual([p['tx'] for p in ports], [None, None])


class TestRenderTx(unittest.TestCase):
    def _port_lines(self, ports, lang='DE'):
        _subject, text = sr.render(sample(ports=ports), lang, now=NOW)
        check_text(self, text)
        lines = text.split('\n')
        idx = lines.index('FUNKPORTS' if lang == 'DE' else 'RADIO PORTS')
        return lines[idx + 2:idx + 2 + len(ports) + 1]

    def test_column(self):
        rows = [{'port': 1, 'type': 'KISSSER', 'baud': 1200, 'frames': 12345, 'load': 7.25, 'tx': 3.14},
                {'port': 2, 'type': 'KISSTCP', 'baud': 9600, 'frames': 5, 'load': 0.0, 'tx': None},
                {'port': 3, 'type': 'KISSSER', 'baud': 1200, 'frames': 0, 'load': 0.0, 'tx': 0.0}]
        head, one, two, three = self._port_lines(rows)
        self.assertTrue(head.endswith('Last %   TX %'), head)
        self.assertTrue(one.endswith('7.2    3.1'), one)
        self.assertTrue(two.endswith('0.0      -'), two)          # no data: '-', never 0
        self.assertTrue(three.endswith('0.0    0.0'), three)
        self.assertEqual(len({len(head), len(one), len(two), len(three)}), 1)

    def test_old_rows_without_tx(self):
        head, one = self._port_lines([{'port': 1, 'type': 'KISSSER', 'baud': 1200, 'frames': 1, 'load': 1.0}],
                                     'EN')
        self.assertTrue(head.endswith('Load %   TX %'), head)
        self.assertTrue(one.endswith('1.0      -'), one)


class TestBlockTx(unittest.TestCase):
    def test_key_only_when_known(self):
        ports = [{'port': 1, 'type': 'KISSSER', 'baud': 1200, 'frames': 9, 'load': 7.25, 'tx': 3.14},
                 {'port': 2, 'type': 'KISSTCP', 'baud': 9600, 'frames': 5, 'load': 0.0, 'tx': None},
                 {'port': 3, 'type': 'KISSSER', 'baud': 1200, 'frames': 0, 'load': 0.0, 'tx': 0.0}]
        status, values = sb.parse_block(sb.build_block(sample(ports=ports), NOW))
        self.assertEqual(status, 'ok')
        self.assertEqual(values['tx.1'], '3.1')
        self.assertNotIn('tx.2', values)
        self.assertEqual(values['tx.3'], '0')
        self.assertEqual(values['port.1'], 'KISSSER,1200,9,7.2')        # port.<n> unchanged (4 fields)

    def test_biggest_block_still_fits(self):
        ports = [{'port': n, 'type': 'KISSSER', 'baud': 115200, 'frames': 10 ** 9 + n, 'load': 99.9, 'tx': 88.8}
                 for n in range(40)]
        data = sample(ports=ports, heard=10 ** 6,
                      routes=[(f'MD{i % 10}R{i:03d}', 'ALIAS9', 'MD2NOD-15', 999) for i in range(100)],
                      forward=[(f'MD{i % 10}B{i:03d}', 99999, 99999, 99999, 99999, 9999) for i in range(100)],
                      netrom={'nodes': 9999, 'neighbours': [(f'MD{i % 10}N{i:03d}-15', 255) for i in range(100)]})
        block = sb.build_block(data, NOW)
        self.assertLessEqual(len(block), sb.BLOCK_MAX)
        self.assertLessEqual(len(block.split('\n')), sb.BLOCK_LINES_MAX)
        status, values = sb.parse_block(block)
        self.assertEqual(status, 'ok')
        self.assertEqual(len([k for k in values if k.startswith('tx.')]), sb.MAX_PORTS)


if __name__ == '__main__':
    unittest.main()
