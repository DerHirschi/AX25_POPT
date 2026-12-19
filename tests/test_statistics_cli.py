"""Characterisation tests (DEV-Statistik S1): CLI PSTAT and CSTAT (cli/cli_commands/cli_cmd_statistics.py).

Pins today's output and data access, including the known faults from
berichte/BERICHT_STATISTIK_ANALYSE.md: PSTAT reads the whole history of every port (F4) and its
column "Bytes TX" is the header share of received frames (F6).
"""
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from cli.cli_commands import cli_cmd_statistics
from cli.cli_commands.cli_cmd_statistics import CliCmdStatistics

from stat_fake import make_clock, row

NOW = datetime(2026, 12, 19, 12, 0, 0)


def _cli_main(params=()):
    cli_main = MagicMock()
    cli_main.connection.my_call_str = 'MD1NODE-1'
    cli_main.connection.to_call_str = 'MD1USR'
    cli_main.cli_lang = 1
    cli_main.cli_name = 'NODE'
    cli_main.cli_encoding = ('utf-8', 'utf-8')
    cli_main.parameter = [p.encode() for p in params]

    def set_parameter(values):
        cli_main.parameter = values

    cli_main.set_parameter.side_effect = set_parameter
    return cli_main


def _port(name):
    port = MagicMock()
    port.portname = name
    return port


class _PstatCase(unittest.TestCase):

    def setUp(self):
        p1 = patch.object(cli_cmd_statistics, 'datetime', make_clock(NOW))
        p2 = patch.object(cli_cmd_statistics.POPT_CFG, 'get_port_CFGs',
                          return_value={0: {'parm_baud': 1200}, 1: {'parm_baud': 9600}})
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        self.rows = {0: [], 1: []}
        self.mh = MagicMock()
        self.mh.PortStat_get_data_by_port.side_effect = lambda port_id: list(self.rows.get(port_id, []))
        self.mh.get_bandwidth.return_value = [0.0] * 60

    def run_pstat(self, *params):
        cli_main = _cli_main(params)
        cli_main.popt_handler.get_MH = self.mh
        cli_main.popt_handler.port_manager.ax25_ports = {0: _port('DW'), 1: _port('AXIP')}
        return CliCmdStatistics(cli_main).cmd_pstat()

    @staticmethod
    def port_line(out, port_id):
        for line in out.split('\r'):
            tokens = line.split()
            if len(tokens) >= 9 and tokens[0] == str(port_id) and tokens[-1].endswith('%'):
                return tokens
        return None

    @staticmethod
    def total_line(out):
        for line in out.split('\r'):
            if line.rstrip().endswith('Total') and not line.startswith('Port'):
                return line.split()
        return None


class TestPstat(_PstatCase):

    def test_sums_window_per_port_and_total(self):
        t = (NOW - timedelta(hours=2)).strftime('%Y-%m-%d %H:%M:%S')
        self.rows[0] = [row(t, 0, N_pack=10, n_I=6, n_UI=3, n_REJ=1, DATA_W_HEADER=4096, DATA=2048),
                        row(t, 0, N_pack=5, n_I=1, n_UI=4, DATA_W_HEADER=2048, DATA=1024)]
        self.rows[1] = [row(t, 1, N_pack=7, n_UI=7, DATA_W_HEADER=1024, DATA=0)]
        out = self.run_pstat()
        self.assertIn('168', out.split('\r')[1])                       # default window: 168 hours
        p0 = self.port_line(out, 0)
        self.assertEqual(p0[1:8], ['DW', '15', '7', '7', '3k', '3k', '1'])
        p1 = self.port_line(out, 1)
        self.assertEqual(p1[1:8], ['AXIP', '7', '0', '7', '0k', '1k', '0'])
        self.assertEqual(self.total_line(out)[:6], ['22', '7', '14', '3k', '4k', '1'])

    def test_F6_bytes_tx_is_header_of_received_frames(self):
        t = (NOW - timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
        self.rows[0] = [row(t, 0, N_pack=1, DATA_W_HEADER=10 * 1024, DATA=8 * 1024)]   # RX only
        p0 = self.port_line(self.run_pstat(), 0)
        self.assertEqual(p0[5:7], ['8k', '2k'])                         # "Bytes RX" = payload, "Bytes TX" = header

    def test_rows_outside_window_are_ignored(self):
        old = (NOW - timedelta(hours=5)).strftime('%Y-%m-%d %H:%M:%S')
        new = (NOW - timedelta(minutes=30)).strftime('%Y-%m-%d %H:%M:%S')
        self.rows[0] = [row(old, 0, N_pack=100), row(new, 0, N_pack=2)]
        self.assertEqual(self.port_line(self.run_pstat('4'), 0)[2], '2')

    def test_F4_reads_full_history_of_every_port(self):
        self.run_pstat('1')
        self.assertEqual(sorted(c.args[0] for c in self.mh.PortStat_get_data_by_port.call_args_list), [0, 1])
        self.mh.PortStat_get_data_by_port_range.assert_not_called()

    def test_hours_parameter_is_clamped(self):
        self.assertIn('168', self.run_pstat('500').split('\r')[1])
        self.assertIn(' 1 ', self.run_pstat('0').split('\r')[1])
        self.assertIn('168', self.run_pstat('abc').split('\r')[1])

    def test_port_without_rows_is_skipped(self):
        t = (NOW - timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
        self.rows[1] = [row(t, 1, N_pack=1)]
        out = self.run_pstat()
        self.assertIsNone(self.port_line(out, 0))
        self.assertIsNotNone(self.port_line(out, 1))

    def test_no_mh(self):
        cli_main = _cli_main()
        cli_main.popt_handler.get_MH = None
        out = CliCmdStatistics(cli_main).cmd_pstat()
        self.assertTrue(out.startswith('\r # '))


def _conn(time, own='MD1NODE-1', disco=True, minutes=10, user='MD1USR'):
    return {'time': time, 'own_call': own, 'disco': disco, 'from_call': user,
            'duration': timedelta(minutes=minutes)}


class TestCstat(unittest.TestCase):

    def run_cstat(self, hist):
        cli_main = _cli_main()
        cli_main.popt_handler.get_MH.get_conn_hist.return_value = hist
        with patch.object(cli_cmd_statistics, 'datetime', make_clock(NOW)):
            return CliCmdStatistics(cli_main).cmd_cstats()

    def test_counts_finished_connections_to_own_call_of_last_7_days(self):
        hist = [
            _conn(NOW - timedelta(hours=1), minutes=10, user='MD1AAA'),
            _conn(NOW - timedelta(days=2), own='MD1NODE-7', minutes=20, user='MD1BBB'),  # other SSID counts
            _conn(NOW - timedelta(days=3), minutes=30, user='MD1AAA'),
            _conn(NOW - timedelta(hours=2), disco=False),                     # connect entry: ignored
            _conn(NOW - timedelta(hours=3), own='MD9XYZ'),                    # other own call: ignored
            _conn(NOW - timedelta(days=8)),                                   # older than 7 days: ignored
        ]
        lines = self.run_cstat(hist).split('\r')
        total = [line for line in lines if line.startswith('Tt ')][0]
        self.assertEqual(total.split()[-1], '3')
        self.assertTrue(any(line.startswith('Number of users') and line.rstrip().endswith(': 2') for line in lines))
        self.assertTrue(any(line.startswith('Total time of connections') and ':  60 minutes' in line
                            for line in lines))
        self.assertTrue(any('20.0 min/connection' in line for line in lines))

    def test_one_line_per_day_of_period(self):
        lines = self.run_cstat([]).split('\r')
        day_lines = [line for line in lines if line[:2].isdigit() and len(line.split()) == 26]
        self.assertEqual(len(day_lines), 8)                             # 7 days back incl. today


if __name__ == '__main__':
    unittest.main()
