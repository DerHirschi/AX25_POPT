"""KOORDINATION>GUI-2-158 (R82): two faults found on a real Windows machine (Testwache, Win7 VM), never on Linux.

W-P1 gui/gui_classes/zoom_pan.py: <KP_Insert> is not a keysym of Tk under Windows - bind() raised TclError and no
     zoom/pan picture opened (routing net picture, NET/ROM net picture) since R71. Reproduced here with a keysym no
     Tk knows (a real TclError, no mock) and with <KP_Insert> refused as Windows does: the picture is built, every
     other key still works, the refusal is logged once at DEBUG.
W-P2 gui/settings/remote_fields.serial_ports: comports() raised PermissionError [WinError 5] and the station
     settings window broke off in __init__. Now the usual names, one WARNING; the window builds.
Counter-check: without the fixes the tests here are red (bind raises / PermissionError reaches the caller).
Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock

from settings_fit_base import PageFitTest, ROOMS
from tests.display_ok import display_ok


class TestSerialPortsRefused(unittest.TestCase):
    def setUp(self):
        from gui.settings import remote_fields
        self.rf = remote_fields
        patch = mock.patch.object(remote_fields, '_PORTS_FAILED', False,
                                  create=True)       # create: the counter-check on the code before the fix
        patch.start()
        self.addCleanup(patch.stop)
        self.local = mock.patch.object(remote_fields, 'remote', return_value=False)
        self.local.start()
        self.addCleanup(self.local.stop)

    def test_permission_error_gives_the_usual_names_once_logged(self):
        denied = PermissionError(13, 'Zugriff verweigert', None, 5)         # [WinError 5]
        with mock.patch('serial.tools.list_ports.comports', side_effect=denied):
            with self.assertLogs('PoPT', 'WARNING') as logs:
                self.assertEqual(self.rf.serial_ports(object()), (list(self.rf.DEFAULT_PORTS), False))
            self.assertEqual(len(logs.records), 1)
            from log_assert import assert_no_logs
            with assert_no_logs(self, 'PoPT', 'WARNING'):
                self.assertEqual(self.rf.serial_ports(object()), (list(self.rf.DEFAULT_PORTS), False))

    def test_ports_listed_as_before(self):
        ports = [mock.Mock(device='COM3'), mock.Mock(device='COM7')]
        with mock.patch('serial.tools.list_ports.comports', return_value=ports):
            self.assertEqual(self.rf.serial_ports(object()), (['COM3', 'COM7'], False))


class TestStationSettingsWithoutPorts(PageFitTest):
    """ the real station settings window, comports() refused as on Windows: it builds, every station tab there """

    def test_window_builds(self):
        from gui.settings import remote_fields
        from gui.settings.guiStationSettings import StationSettingsWin
        with mock.patch('serial.tools.list_ports.comports', side_effect=PermissionError(13, 'denied', None, 5)), \
                mock.patch.object(remote_fields, '_PORTS_FAILED', False, create=True), self.assertLogs('PoPT', 'WARNING'):
            _top, page = self.build(StationSettingsWin, *ROOMS[0])
        self.assertTrue(page._tab_list)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestZoomPanUnknownKeysym(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.canvas = tk.Canvas(self.root, width=200, height=100)
        from gui.gui_classes import zoom_pan
        self.zp = zoom_pan
        patch = mock.patch.object(zoom_pan, '_UNKNOWN_SEQS', set(), create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def bound(self):
        return set(self.canvas.bind())

    def test_a_keysym_no_tk_knows(self):
        with self.assertRaises(tk.TclError):           # the premise: Tk refuses it (as Windows <KP_Insert>)
            self.canvas.bind('<KP_NoSuchKeyR82>', lambda _e: None)
        keys = self.zp.FIT_KEYS + ('<KP_NoSuchKeyR82>',)
        with mock.patch.object(self.zp, 'FIT_KEYS', keys), self.assertLogs('PoPT', 'DEBUG') as logs:
            view = self.zp.ZoomPan(self.canvas, lambda: None)
            view.bind()
            view.bind()                                 # a second picture: not logged again
        self.assertEqual(sum('KP_NoSuchKeyR82' in r.getMessage() for r in logs.records), 1)
        bound = self.bound()
        for seq in ('0', '+', '-', '<Key-KP_0>', '<Button-1>', '<B1-Motion>'):     # as Tk names them
            self.assertIn(seq, bound)

    def test_kp_insert_refused_as_on_windows(self):
        real = tk.Canvas.bind

        def windows_bind(widget, seq=None, func=None, add=None):
            if seq == '<KP_Insert>':
                raise tk.TclError('bad event type or keysym "KP_Insert"')
            return real(widget, seq, func, add)
        with mock.patch.object(tk.Canvas, 'bind', windows_bind), self.assertLogs('PoPT', 'DEBUG'):
            view = self.zp.ZoomPan(self.canvas, lambda: None)
            view.bind()
        self.assertIn('0', self.bound())                # Tk's name of <Key-0>
        self.assertIn('<Key-Left>', self.bound())


if __name__ == '__main__':
    unittest.main()
