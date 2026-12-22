import cli  # noqa: F401
import logging
import unittest
from unittest.mock import patch

from cli import cli_cmd_log as cmd_log
from cli_fake import make_cli


def run(c, cmd, args=''):
    c.set_parameter([a.encode() for a in args.split()])
    c._cmd = cmd.encode()
    return c._find_cmd()


class TestCmdLog(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.listener = self.events.append
        cmd_log.add_listener(self.listener)

    def tearDown(self):
        cmd_log.remove_listener(self.listener)

    def cli(self, allowed=('ECHO', 'HELP', 'CONNECT', 'CONV', 'PSTAT', 'PORT')):
        c, _sent = make_cli('NODE', allowed=list(allowed))
        c._connection.port_id = 1
        c._connection.ch_index = 3
        c._connection.axip_add = ()
        return c

    def test_ok_with_args(self):
        run(self.cli(), 'PS', '24')
        ev = self.events[-1]
        self.assertEqual((ev['cmd'], ev['args'], ev['res']), ('PSTAT', '24', 'ok'))
        self.assertEqual((ev['port'], ev['ch'], ev['peer'], ev['cli_type']), (1, 3, 'MD1USR', 'NODE'))
        self.assertFalse(ev['sysop'])
        self.assertEqual(ev['ip'], '')

    def test_free_text_only_length(self):
        run(self.cli(), 'ECHO', 'secret text')
        self.assertEqual(self.events[-1]['args'], '<11 chars>')

    def test_unknown_ambiguous_denied(self):
        c = self.cli()
        run(c, 'XYZXYZXYZXYZXYZXYZXYZXYZ', 'arg')
        ev = self.events[-1]
        self.assertEqual((ev['res'], len(ev['cmd']), ev['args']), ('unknown', 20, ''))
        run(self.cli(allowed=('LINKS', 'LINFO')), 'LIN')       # CO is CONNECT since the TNN check
        self.assertEqual((self.events[-1]['res'], self.events[-1]['cmd']), ('ambiguous', 'LIN'))
        run(c, 'QUIT')
        self.assertEqual((self.events[-1]['res'], self.events[-1]['cmd']), ('denied', 'QUIT'))

    def test_listener_idempotent_and_remove(self):
        cmd_log.add_listener(self.listener)
        run(self.cli(), 'PORT')
        self.assertEqual(len(self.events), 1)
        cmd_log.remove_listener(self.listener)
        run(self.cli(), 'PORT')
        self.assertEqual(len(self.events), 1)

    def test_broken_listener_does_not_stop_command(self):
        def broken(_ev):
            raise RuntimeError('boom')
        cmd_log.add_listener(broken)
        try:
            out = run(self.cli(), 'ECHO', 'hi')
        finally:
            cmd_log.remove_listener(broken)
        self.assertEqual(out, 'hi\r')
        self.assertEqual(self.events[-1]['res'], 'ok')

    def test_no_line_without_handler(self):
        """ Without DEV-Logs' file handler nothing is written (never into the main log). """
        with patch.object(cmd_log._logger, 'handlers', []), \
                patch.object(cmd_log._logger, 'info') as info:
            run(self.cli(), 'PORT')
        info.assert_not_called()

    def test_line_with_handler(self):
        """ With a handler attached (DEV-Logs) one line per command, free text only as length. """
        with patch.object(cmd_log._logger, 'handlers', [logging.NullHandler()]), \
                patch.object(cmd_log._logger, 'info') as info:
            run(self.cli(), 'ECHO', 'secret text')
        line = info.call_args[0][0]
        self.assertIn('Port 1 CH 3', line)
        self.assertIn('NODE cmd=ECHO args="<11 chars>" res=ok sysop=0', line)
        self.assertNotIn('secret', line)

    def test_switch_off_no_line(self):
        """ log_cfg['cmd_log'] False: no file line, listeners still get the event. """
        with patch.object(cmd_log._logger, 'handlers', [logging.NullHandler()]), \
                patch.object(cmd_log, 'is_enabled', return_value=False), \
                patch.object(cmd_log._logger, 'info') as info:
            run(self.cli(), 'PORT')
        info.assert_not_called()
        self.assertEqual(self.events[-1]['cmd'], 'PORT')

    def test_switch_reads_log_cfg(self):
        with patch('cfg.popt_config.POPT_CFG.get_logging_cfg', return_value={'cmd_log': False}):
            self.assertFalse(cmd_log.is_enabled())
        with patch('cfg.popt_config.POPT_CFG.get_logging_cfg', return_value={}):
            self.assertTrue(cmd_log.is_enabled())

    def test_host_commands_masked(self):
        """ Commands with IPs/hosts as arguments declare log_args='mask'. """
        from cli.cli_commands.cli_cmd_ip import CliCmdIp
        from cli.cli_commands.cli_cmd_security import CliCmdSecurity
        from cli.cli_commands.cli_cmd_telnet import CliCmdTelnet
        decl = {c.name: c.log_args for m in (CliCmdIp, CliCmdSecurity, CliCmdTelnet) for c in m.CLI_CMDS}
        for name in ('IPROUTE', 'ARP', 'IPADDR', 'PING', 'SEC', 'TNLOG'):
            self.assertEqual(decl[name], cmd_log.LOG_MASK, name)
        masked = cmd_log.mask_args(['BAN', '192.0.2.7', '60'], cmd_log.LOG_MASK)
        self.assertNotIn('192.0.2.7', masked)
        self.assertTrue(masked.startswith('BAN '))

    def test_mask_modes(self):
        self.assertEqual(cmd_log.mask_args(['a', 'b'], cmd_log.LOG_NONE), '<3 chars>')
        self.assertEqual(cmd_log.mask_args([], cmd_log.LOG_NONE), '')
        masked = cmd_log.mask_args(['host.example.org', '8093'], cmd_log.LOG_MASK)
        self.assertNotIn('example', masked)


if __name__ == '__main__':
    unittest.main()
