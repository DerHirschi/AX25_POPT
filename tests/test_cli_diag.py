import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Sysop commands DEBUG (PRIO 65 D3c) and DUMP (D2a) on the core of DEV-Logs (core/diag): only after the
SYS login (fail closed), DEBUG switches the station debug of a call, DUMP sends the snapshot table from
the connection's cron once the helper thread is done, only in the command state. Invented calls only.
"""
import unittest
from unittest.mock import MagicMock, patch

from cli_fake import make_cli


def run(c, sent, line: bytes) -> str:
    sent.clear()
    c.cli_exec(line + b'\r')
    return b''.join(sent).decode('utf-8', 'ignore')


class TestDebug(unittest.TestCase):
    def setUp(self):
        self.reg = MagicMock()
        self.reg.on.return_value = (True, 'MD1ABC on for 15 min, 1 link(s)')
        self.reg.off.return_value = True
        self.reg.active.return_value = {}
        p = patch('core.diag.station_debug.STATION_DEBUG', self.reg)
        p.start()
        self.addCleanup(p.stop)

    def _cli(self, sysop=True):
        c, sent = make_cli('NODE', sysop=sysop)
        c.change_cli_state(1)
        return c, sent

    def test_on_with_minutes(self):
        c, sent = self._cli()
        out = run(c, sent, b'DEBUG MD1ABC ON 15')
        self.reg.on.assert_called_once()
        args, kw = self.reg.on.call_args
        self.assertEqual(args[0], 'MD1ABC')
        self.assertEqual(kw.get('minutes'), 15)
        self.assertIn('station_debug.log', out)

    def test_minutes_capped_and_default(self):
        c, sent = self._cli()
        run(c, sent, b'DEBUG MD1ABC ON 99')
        self.assertEqual(self.reg.on.call_args[1].get('minutes'), 60)
        run(c, sent, b'DEBUG MD1ABC-2 ON')
        self.assertEqual(self.reg.on.call_args[0][0], 'MD1ABC-2')
        self.assertEqual(self.reg.on.call_args[1].get('minutes'), 60)

    def test_off_and_list(self):
        c, sent = self._cli()
        self.assertIn('off', run(c, sent, b'DEBUG MD1ABC OFF'))
        self.reg.off.assert_called_once()
        self.reg.active.return_value = {'MD1ABC': 600}
        out = run(c, sent, b'DEBUG')
        self.assertIn('MD1ABC', out)
        self.assertIn('10 min', out)

    def test_refused_by_the_core(self):
        c, sent = self._cli()
        self.reg.on.return_value = (False, 'at most 4 stations (A, B, C, D)')
        self.assertIn('at most 4', run(c, sent, b'DEBUG MD1ABC ON'))

    def test_bad_input_does_nothing(self):
        c, sent = self._cli()
        for line in (b'DEBUG MD1ABC', b'DEBUG MD1ABC TOGGLE', b'DEBUG MD1/X ON', b'DEBUG MD1ABC ON 0',
                     b'DEBUG MD1ABC ON 123', b'DEBUG MD1ABC OFF 5', b'DEBUG 192.0.2.1 ON'):
            self.assertIn('Syntax', run(c, sent, line), line)
        self.reg.on.assert_not_called()
        self.reg.off.assert_not_called()

    def test_no_sysop_no_debug(self):
        c, sent = self._cli(sysop=False)
        self.assertNotIn('DEBUG', c.get_allowed_cmds())
        mod = c._diag_cmds
        c._parameter = [b'MD1ABC', b'ON']
        self.assertIn('SYS login', mod.cmd_debug())
        self.reg.on.assert_not_called()

    def test_rights_check_error_is_no(self):
        c, _ = self._cli()
        c.sysop_right = MagicMock(side_effect=RuntimeError('x'))
        mod = c._diag_cmds
        c._parameter = [b'MD1ABC', b'ON']
        self.assertIn('SYS login', mod.cmd_debug())
        self.reg.on.assert_not_called()


class TestDump(unittest.TestCase):
    def setUp(self):
        self.snap = MagicMock(return_value={'conns': []})
        self.fmt = MagicMock(return_value='PoPT dump\nPort Name\nConnections: 0')
        for target, mock in (('core.diag.station_dump.snapshot_all', self.snap),
                             ('core.diag.station_dump.format_text', self.fmt)):
            p = patch(target, mock)
            p.start()
            self.addCleanup(p.stop)

    def _dump(self, line=b'DUMP', sysop=True):
        c, sent = make_cli('NODE', sysop=sysop)
        c.change_cli_state(1)
        out = run(c, sent, line)
        thread = c._diag_cmds._dump_thread
        if thread is not None:
            thread.join(5)
        return c, sent, out

    def test_table_comes_from_the_cron(self):
        c, sent, out = self._dump(b'DUMP MD1ABC')
        self.assertIn('snapshot', out)
        self.assertEqual(self.snap.call_args[0][1], 'MD1ABC')
        sent.clear()
        c.cli_cron()
        table = b''.join(sent).decode()
        self.assertIn('PoPT dump\rPort Name\rConnections: 0', table)
        sent.clear()
        c.cli_cron()                                   # sent once
        self.assertNotIn('PoPT dump', b''.join(sent).decode())

    def test_held_outside_the_command_state(self):
        c, sent, _ = self._dump()
        self.assertEqual(self.snap.call_args[0][1], '')
        c._StateManager.set_state_index(c._aprs_chat_cmds.own_state_id)     # e.g. APRS chat
        self.assertNotEqual(c.state_index, 1)
        sent.clear()
        c._diag_cmds.cron()
        self.assertEqual(sent, [])
        c._StateManager.set_state_index(1)
        c._diag_cmds.cron()
        self.assertIn('PoPT dump', b''.join(sent).decode())

    def test_one_at_a_time_and_cleanup(self):
        c, sent, _ = self._dump()
        self.assertIn('still running', run(c, sent, b'DUMP'))
        c._diag_cmds.cleanup()
        sent.clear()
        c._diag_cmds.cron()
        self.assertEqual(sent, [])

    def test_failure_is_a_line(self):
        self.snap.side_effect = RuntimeError('x')
        c, sent, _ = self._dump()
        sent.clear()
        c.cli_cron()
        self.assertIn('DUMP failed (RuntimeError)', b''.join(sent).decode())

    def test_no_sysop_no_dump(self):
        c, sent = make_cli('NODE', sysop=False)
        self.assertNotIn('DUMP', c.get_allowed_cmds())
        self.assertIn('SYS login', c._diag_cmds.cmd_dump())
        self.assertIsNone(c._diag_cmds._dump_thread)
        self.snap.assert_not_called()

    def test_bad_call(self):
        c, sent, out = self._dump(b'DUMP MD1/X')
        self.assertIn('Syntax', out)
        self.snap.assert_not_called()


class TestRealCore(unittest.TestCase):
    """ the real core of DEV-Logs behind the commands: the interfaces fit """
    def test_debug_and_dump_with_the_core(self):
        import os
        import tempfile
        from types import SimpleNamespace
        from core.diag.station_debug import StationDebug
        tmp = tempfile.mkdtemp()
        reg = StationDebug(path=os.path.join(tmp, 'station_debug.log'))
        self.addCleanup(reg.close)
        handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={}),
                                  get_all_connections=lambda: {},
                                  connection_manager=SimpleNamespace(l4_sessions={}))
        with patch('core.diag.station_debug.STATION_DEBUG', reg):
            c, sent = make_cli('NODE', sysop=True)
            c.change_cli_state(1)
            c._diag_cmds._popt_handler = handler
            self.assertIn('MD1ABC on for 5 min', run(c, sent, b'DEBUG MD1ABC ON 5'))
            self.assertIn('MD1ABC', reg.active())
            self.assertIn('MD1ABC', run(c, sent, b'DEBUG'))
            run(c, sent, b'DEBUG MD1ABC OFF')
            self.assertEqual(reg.active(), {})
            run(c, sent, b'DUMP')
            c._diag_cmds._dump_thread.join(5)
            sent.clear()
            c.cli_cron()
            self.assertIn('Connections: 0', b''.join(sent).decode())


if __name__ == '__main__':
    unittest.main()
