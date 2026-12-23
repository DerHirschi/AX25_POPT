""" NetRomL4Session.conn_cleanup: an error in cli.cli_conn_cleanup (APRS chat, monitor, games, file area,
DUMP are cleaned up one after another there) was swallowed without a trace. It must be logged; the rest of
the clean-up (PRP close) still runs. """
import types
import unittest
from unittest import mock

from ax25.ax25_netrom import l4_session
from ax25.ax25_netrom.l4_session import NetRomL4Session
from log_assert import assert_no_logs


class _Cli:
    def __init__(self, exc=None):
        self.exc = exc
        self.calls = 0

    def cli_conn_cleanup(self):
        self.calls += 1
        if self.exc:
            raise self.exc


def _session(cli):
    ses = NetRomL4Session.__new__(NetRomL4Session)
    ses.cli = cli
    ses.link_disco = lambda: None
    ses._prp_remote = types.SimpleNamespace(close=mock.Mock())
    return ses


class TestL4CliCleanupLog(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(l4_session, 'ft_disconnected', lambda _ses: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cli_cleanup_error_is_logged(self):
        cli = _Cli(RuntimeError('aprs chat gone'))
        ses = _session(cli)
        with self.assertLogs('PoPT', level='ERROR') as cm:
            ses.conn_cleanup()
        self.assertEqual(cli.calls, 1)
        self.assertTrue(any('CLI cleanup failed' in line and 'aprs chat gone' in line for line in cm.output),
                        cm.output)
        ses._prp_remote.close.assert_called_once_with()

    def test_clean_cleanup_is_quiet(self):
        cli = _Cli()
        ses = _session(cli)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            ses.conn_cleanup()
        self.assertEqual(cli.calls, 1)
        ses._prp_remote.close.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
