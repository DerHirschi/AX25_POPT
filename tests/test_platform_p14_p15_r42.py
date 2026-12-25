"""Platform audit r42 part 3, P14/P15 (KOORDINATION>TNC-20): choices Windows cannot use are not offered.

P14: TNC2-EMU transport 'pty' needs os.openpty and termios; on Windows the start only said 'PTY is not available'.
P15: printer target 'lpr' (CUPS/BSD print service) always ended in 'lpr/lp is not installed' on Windows.
Both are left out of the boxes there; a saved value stays visible (the user must see what is set), the printer
page then shows how to print on Windows. Counter checks: on Linux both are offered, no hint.
"""
import sys
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports.tnc_emu import emu_const   # pty_available lives there since R60
from ax25.ax25_ports.tnc_emu.transport import PtyTransport, TransportError, pty_available
from cfg.string_tab import STR_TABLE
from gui.settings import printer_model as pm
from gui.settings.port_settings import tnc2emu_model


class TestPtyAvailable(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only')
    def test_linux_has_it(self):
        self.assertTrue(pty_available())

    def test_windows_platform(self):
        with mock.patch.object(emu_const.sys, 'platform', 'win32'):
            self.assertFalse(pty_available())

    def test_no_fcntl(self):
        with mock.patch.dict(sys.modules, {'fcntl': None}):
            self.assertFalse(pty_available())

    def test_no_openpty(self):
        with mock.patch.object(emu_const, 'os', mock.Mock(spec=[])):
            self.assertFalse(pty_available())

    def test_open_refused_clearly(self):
        with mock.patch.object(emu_const.sys, 'platform', 'win32'):
            with self.assertRaises(TransportError):
                PtyTransport({}, 1).open()


class TestTransportsOffered(unittest.TestCase):
    def test_with_pty(self):
        self.assertEqual(tnc2emu_model.transports_offered('tcp', has_pty=True), ('tcp', 'pty', 'serial'))

    def test_without_pty(self):
        self.assertEqual(tnc2emu_model.transports_offered('tcp', has_pty=False), ('tcp', 'serial'))

    def test_saved_pty_stays_visible(self):
        self.assertIn('pty', tnc2emu_model.transports_offered('pty', has_pty=False))

    def test_windows_end_to_end(self):
        with mock.patch.object(emu_const.sys, 'platform', 'win32'):
            self.assertNotIn('pty', tnc2emu_model.transports_offered('serial'))


class TestPrinterTargets(unittest.TestCase):
    def values(self, current, platform):
        return set(pm.choice_texts('target', 1, current=current, platform=platform).values())

    def test_linux_all(self):
        self.assertEqual(self.values('file', 'linux'), {'device', 'serial', 'lpr', 'file'})
        self.assertEqual(pm.target_hint('lpr', 'linux'), '')

    def test_windows_no_lpr(self):
        self.assertEqual(self.values('file', 'win32'), {'device', 'serial', 'file'})

    def test_windows_saved_lpr_visible_with_hint(self):
        self.assertIn('lpr', self.values('lpr', 'win32'))
        self.assertEqual(pm.target_hint('lpr', 'win32'), 'prn_hint_lpr_unavailable')
        self.assertEqual(pm.target_hint('device', 'win32'), '')

    def test_other_choice_fields_untouched(self):
        with mock.patch.object(sys, 'platform', 'win32'):
            self.assertEqual(len(pm.choice_texts('codec', 1)), 4)

    def test_hint_text_every_language(self):
        texts = STR_TABLE['prn_hint_lpr_unavailable']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all('LPT1' in t for t in texts))


if __name__ == '__main__':
    unittest.main()
