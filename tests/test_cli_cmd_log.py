import cli  # noqa: F401
import logging
import unittest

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
        run(c, 'CO')
        self.assertEqual((self.events[-1]['res'], self.events[-1]['cmd']), ('ambiguous', 'CO'))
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
        cmd_log_logger = logging.getLogger(cmd_log.LOGGER_NAME)
        self.assertEqual(cmd_log_logger.handlers, [])
        with self.assertNoLogs(cmd_log.LOGGER_NAME, level='INFO') if hasattr(self, 'assertNoLogs') else _nullctx():
            run(self.cli(), 'PORT')

    def test_mask_modes(self):
        self.assertEqual(cmd_log.mask_args(['a', 'b'], cmd_log.LOG_NONE), '<3 chars>')
        self.assertEqual(cmd_log.mask_args([], cmd_log.LOG_NONE), '')
        masked = cmd_log.mask_args(['host.example.org', '8093'], cmd_log.LOG_MASK)
        self.assertNotIn('example', masked)


class _nullctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


if __name__ == '__main__':
    unittest.main()
