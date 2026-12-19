import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""WX history of one station (CLI ``WX <call>``): non-numeric values are left out of the
graphs as before, and are now counted in one DEBUG line instead of being dropped silently."""
import unittest
from unittest.mock import MagicMock, patch

from cli.cli_commands.cli_cmd_statistics import CliCmdStatistics


def _row(hour, temp='12.5', pres='1013.2', hum='80'):
    """One row as returned by aprsWX_get_data_f_call (only the columns the CLI reads)."""
    row = [''] * 18
    row[0] = pres
    row[1] = hum
    row[3] = '0.0'
    row[5] = temp
    row[7] = '3'
    row[9] = '0'
    row[11] = 'test station'
    row[12] = 'JO00AA'
    row[15] = f'2026-12-19 {hour:02d}:00:00'
    row[16] = '5'
    row[17] = 'P0'
    return row


def _make(rows):
    cli_main = MagicMock()
    cli_main.connection.my_call_str = 'MD1NODE'
    cli_main.connection.to_call_str = 'MD1USR'
    cli_main.cli_lang = 1
    cli_main.cli_name = 'NODE'
    aprs = cli_main.popt_handler.get_aprs_ais.return_value
    aprs.get_wx_data_f_call.return_value = list(rows)
    return CliCmdStatistics(cli_main)


class TestWxFromCall(unittest.TestCase):

    def test_numeric_values_no_debug_line(self):
        cmd = _make([_row(h) for h in (12, 11, 10)])
        with patch('cli.cli_commands.cli_cmd_statistics.logger') as log:
            out = cmd._get_wx_fm_call_cli_out('MD1WX', max_ent=10)
        self.assertIn('WX-Station: MD1WX', out)
        log.debug.assert_not_called()

    def test_non_numeric_value_is_skipped_and_counted(self):
        rows = [_row(12), _row(11, temp='n/a'), _row(10, hum='--')]
        cmd = _make(rows)
        with patch('cli.cli_commands.cli_cmd_statistics.logger') as log:
            out = cmd._get_wx_fm_call_cli_out('MD1WX', max_ent=10)
        self.assertIn('WX-Station: MD1WX', out)
        log.debug.assert_called_once()
        self.assertIn('MD1WX: 2 non-numeric values skipped', log.debug.call_args[0][0])
        log.error.assert_not_called()
        log.warning.assert_not_called()


if __name__ == '__main__':
    unittest.main()
