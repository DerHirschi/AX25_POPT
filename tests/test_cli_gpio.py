"""
CLI command GPIO (PRIO 106, PRP_GPIO.md section 10, test T8): switch off = unknown command, SYS login for every
subcommand, the explicit rights of the call (gpio_read / gpio_set with the login), the same checks and the audit
of the UI service (way 'cli'). Fakes only, no PoPT start.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from unittest import mock

from cli_fake import make_cli, resolve
from prp.prp_gpio import backend, wiring
from prp_gpio_fake import FakeAudit, FakeGpio

CALL = 'MD2SYS'


class Base(unittest.TestCase):
    def setUp(self):
        self.gpio = FakeGpio()
        self.audit = FakeAudit()
        self.on = True
        self.rights = {'gpio_read', 'gpio_set'}
        self.notice = mock.Mock()
        self._patch(wiring, 'switch_on', lambda: self.on)
        self._patch(wiring, 'make_audit', lambda by='cli': self.audit)
        self._patch(wiring, 'notice', self.notice)
        self._patch(backend, 'get_backend', lambda core=None: self.gpio)

    def _patch(self, obj, name, new):
        p = mock.patch.object(obj, name, new)
        p.start()
        self.addCleanup(p.stop)

    def cli(self, sysop=True):
        c, _ = make_cli('NODE', sysop=sysop, call=CALL)
        c.rights_manager.is_cli_right.side_effect = lambda call, right, *a, **k: right in self.rights
        c.rights_manager.is_blocked.return_value = False
        return c

    def run_cmd(self, c, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return c._gpio_cmds.cmd_gpio()


class TestGpioCli(Base):
    def test_registered_as_sysop_command(self):
        from cli.cli_const import CLI_SYSOP_ONLY_CMDS
        self.assertEqual(CLI_SYSOP_ONLY_CMDS['GPIO'], '')
        c = self.cli()
        self.assertEqual(resolve(c, 'GPIO'), 'GPIO')
        self.assertEqual(resolve(c, 'GPI'), 'GPIO')

    def test_switch_off_answers_like_unknown(self):
        c = self.cli()
        unknown = c._unknown_cmd_text()
        self.on = False
        for args in ('', 'SET 17 1 60', 'SENS'):
            with self.subTest(args=args):
                self.assertEqual(self.run_cmd(c, args), unknown)
        self.assertEqual(self.gpio.writes, [])

    def test_switch_error_is_off(self):
        c = self.cli()

        def broken():
            raise RuntimeError('cfg')
        self._patch(wiring, 'switch_on', broken)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.run_cmd(c), c._unknown_cmd_text())

    def test_t8_no_sys_login(self):
        """ T8: without SYS neither reading nor switching, even with both rights; counter-check with SYS """
        c = self.cli(sysop=False)
        for args in ('', '17', 'SENS', 'SET 17 1 60', 'PULSE 17 100'):
            with self.subTest(args=args):
                self.assertIn('SYS', self.run_cmd(c, args))
        self.assertEqual((self.gpio.writes, self.gpio.pulses, self.audit.entries), ([], [], []))
        out = self.run_cmd(self.cli(sysop=True), 'SET 17 1 60')
        self.assertIn('DONE', out)
        self.assertEqual(self.gpio.writes, [(17, 1, 60, CALL, 'cli')])

    def test_not_in_command_list_without_sys(self):
        c = self.cli(sysop=False)
        self.assertNotIn('GPIO', c.get_allowed_cmds())
        self.assertIn('GPIO', self.cli(sysop=True).get_allowed_cmds())

    def test_list(self):
        out = self.run_cmd(self.cli())
        lines = [x for x in out.split('\r') if x]
        self.assertTrue(lines[0].startswith(' #  BCM'))
        self.assertEqual(len(lines), 5)                                 # 4 readable pins
        row17 = next(x for x in lines if x.split()[0] == '17')
        self.assertEqual(row17.split()[1:5], ['11', 'Relais', 'out', '0'])
        self.assertIn('switch', row17)
        self.assertTrue(all(len(x) <= 79 for x in lines))

    def test_list_without_set_right_shows_no_switch(self):
        self.rights = {'gpio_read'}
        out = self.run_cmd(self.cli())
        self.assertNotIn('switch', out)

    def test_no_read_right(self):
        self.rights = set()
        self.assertIn('NO_READ_RIGHT', self.run_cmd(self.cli()))
        self.notice.assert_called()

    def test_one_pin(self):
        out = self.run_cmd(self.cli(), '17')
        self.assertIn('rest 0 (start value), on max 3600 s, pulse max 5000 ms', out)
        self.assertIn('not released', self.run_cmd(self.cli(), '5'))
        self.assertIn('GPIO [<pin>]', self.run_cmd(self.cli(), '99'))  # usage

    def test_sens(self):
        out = self.run_cmd(self.cli(), 'SENS')
        self.assertIn('21.5 C', out)
        self.assertIn('48.0 C (old)', out)
        self.assertNotIn(' 9 ', out)                                    # not released

    def test_set_rules_and_audit(self):
        c = self.cli()
        self.assertIn('TOO_LONG', self.run_cmd(c, 'SET 17 1'))           # 17 has a time limit
        self.assertIn('NOT_RELEASED', self.run_cmd(c, 'SET 4 1 10'))     # an input
        self.assertIn('DONE', self.run_cmd(c, 'SET 22 0'))               # 22 has no time limit
        self.assertEqual([e[2]['way'] for e in self.audit.entries], ['cli'] * 3)
        self.assertEqual(self.gpio.writes, [(22, 0, 0, CALL, 'cli')])
        for bad in ('SET 17 2', 'SET 17 1 x', 'SET 28 1 1', 'SET 17 1 99999'):
            with self.subTest(bad=bad):
                self.assertIn('GPIO [<pin>]', self.run_cmd(c, bad))

    def test_set_needs_set_right(self):
        self.rights = {'gpio_read'}
        self.assertIn('NO_SET_RIGHT', self.run_cmd(self.cli(), 'SET 17 1 60'))
        self.assertEqual(self.gpio.writes, [])
        self.assertEqual(self.audit.entries[0][2]['result'], 'NO_SET_RIGHT')

    def test_audit_down_busy(self):
        self.audit.ok = False
        self.assertIn('BUSY', self.run_cmd(self.cli(), 'SET 17 1 60'))
        self.assertIn('BUSY', self.run_cmd(self.cli(), 'PULSE 17 100'))
        self.assertEqual((self.gpio.writes, self.gpio.pulses), ([], []))
        self.assertIn('Relais', self.run_cmd(self.cli()))                # reading stays

    def test_pulse(self):
        c = self.cli()
        self.assertIn('DONE', self.run_cmd(c, 'PULSE 17 100'))
        self.assertIn('TOO_LONG', self.run_cmd(c, 'PULSE 17 6000'))
        self.assertIn('TOO_LONG', self.run_cmd(c, 'PULSE 22 10'))        # no pulse released
        self.assertIn('GPIO [<pin>]', self.run_cmd(c, 'PULSE 17 0'))

    def test_gpio_error_busy(self):
        self.gpio.fail = OSError('line')
        with self.assertLogs(level='WARNING'):
            self.assertIn('BUSY', self.run_cmd(self.cli(), 'SET 17 1 60'))
        self.assertEqual(self.audit.entries[-1][2]['result'], 'error')

    def test_no_device(self):
        self.gpio = None
        self.assertIn('NO_DEVICE', self.run_cmd(self.cli()))


if __name__ == '__main__':
    unittest.main()
