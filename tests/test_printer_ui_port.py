import cli  # noqa: F401  (import order: avoids circular imports)
"""R58 (KOORDINATION>CONFIG-80/82): facade area printer (core/printer/printer_ui_port.py) - printer.test_page, the
test page of the printer settings page. admin, local only, slow, result '' or prn_err_*. Fail-closed target check:
a raw device only below /dev/ and never a regular file. Counter-checks: refused over the network and for an
operator; the target checks refuse a regular file and a path outside /dev/.

Writes only into a temporary directory (file target). No printer, no Tk."""
import os
import tempfile
import unittest

import core.printer.printer_ui_port as P
from cfg.printer_cfg import getNew_printer_cfg
from core.ui_port import COMMANDS, CommandRefused, LocalClient, NetSession
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


class TestPrinterUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.printer.printer_ui_port'
    AREA = 'printer'
    SAMPLE_ARGS = {'cfg': dict(getNew_printer_cfg(), target='lpr', lpr_queue='EPSON')}

    def make_core(self):
        return fake_core()


def _cfg(**kw):
    return dict(getNew_printer_cfg(), **kw)


class PrinterTestPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_cmd(self, cfg):
        return COMMANDS['printer.test_page'].fnc(fake_core(), cfg=cfg)

    def test_file_target_prints(self):
        path = os.path.join(self.tmp.name, 'out.prn')
        self.assertEqual(self.run_cmd(_cfg(target='file', file=path)), '')
        with open(path, 'rb') as handle:
            self.assertIn(b'PoPT printer test page', handle.read())

    def test_error_key_as_result(self):
        self.assertEqual(self.run_cmd(_cfg(target='file', file=self.tmp.name)), 'prn_err_error')   # a directory
        self.assertEqual(self.run_cmd(_cfg(target='file', file='')), 'prn_err_no_target')

    def test_device_only_below_dev(self):
        """ fail-closed: the device write opens without truncating - a regular file would be overwritten """
        victim = os.path.join(self.tmp.name, 'victim.txt')
        with open(victim, 'w', encoding='utf-8') as handle:
            handle.write('keep me')
        for path in (victim, '/dev/../' + victim.lstrip('/'), 'relative/lp0', '/etc/passwd-not-there'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                P.checked_cfg(_cfg(target='device', device=path), is_posix=True)
        if os.name != 'nt':
            with self.assertRaises(ValueError):                 # the command itself refuses it
                self.run_cmd(_cfg(target='device', device=victim))
        with open(victim, encoding='utf-8') as handle:
            self.assertEqual(handle.read(), 'keep me')
        with self.assertRaises(ValueError):
            P.checked_cfg('no dict')

    def test_counter_check_devices_pass(self):
        conf = P.checked_cfg(_cfg(target='device', device='/dev/usb/lp0'), is_posix=True, isfile=lambda p: False)
        self.assertEqual(conf['device'], '/dev/usb/lp0')
        conf = P.checked_cfg(_cfg(target='device', device='LPT1'), is_posix=False)      # Windows names stay
        self.assertEqual(conf['device'], 'LPT1')
        self.assertEqual(P.checked_cfg(_cfg(target='device', device=''), is_posix=True)['device'], '')
        self.assertNotIn('unknown', P.checked_cfg(dict(_cfg(), unknown=1)))             # normalized

    def test_admin_local_slow_result(self):
        cmd = COMMANDS['printer.test_page']
        self.assertTrue(cmd.slow and cmd.local_only and cmd.result)
        self.assertEqual(cmd.role, 'admin')
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        args = {'cfg': _cfg(target='file', file=os.path.join(self.tmp.name, 'x.prn'))}
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').call('printer.test_page', **args)
        with self.assertRaises(CommandRefused):
            NetSession(core, 'operator').call('printer.test_page', **args)
        self.assertFalse(os.path.exists(args['cfg']['file']))


if __name__ == '__main__':
    unittest.main()
