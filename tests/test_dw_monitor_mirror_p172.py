"""
P172 S5 point 4 (KOORDINATION>DIREWOLF-45, list of DEV-GUI-2): the Direwolf monitor of the main window took its
ports from this computer's config (POPT_CFG.get_port_CFGs) - in the remote GUI the pane followed the local ports.
Now: the ports come from the main window's CfgMirror (the station's); the remote GUI (no popt_handler, SECURITY-449)
reads the programs from the station (KOORDINATION>DIREWOLF-49). Needs a display for the built host.
"""
import inspect
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from gui.guiMain import ui_access
from gui.guiMain.frames import guiMain_DwMonitor as host_mod
from tests.display_ok import display_ok

PORTS_STATION = {3: dict(parm_PortName='DW-2m', parm_ext_instance='dw1')}
PORTS_LOCAL = {1: dict(parm_PortName='AXIP', parm_ext_instance='')}


class TestSource(unittest.TestCase):
    def test_no_local_config_in_the_module(self):
        self.assertNotIn('POPT_CFG', inspect.getsource(host_mod))


class TestRemote(unittest.TestCase):
    def test_remote_gui_monitor_from_the_station(self):
        """ RemoteBoot: the main window has no popt_handler - the ports come from the mirror, the programs from the
        station (ext.instance, tests/test_dw_monitor_remote_p180.py); no local config is read """
        from cfg.popt_config import POPT_CFG
        from gui.guiMain.dw_monitor_remote import RemoteDwSource
        for spec in (['channel_index'], ['channel_index', '_popt_handler']):
            gui = mock.MagicMock(spec=spec)
            if '_popt_handler' in spec:
                gui._popt_handler = None
            mirror = _Mirror()
            with self.subTest(spec=spec), mock.patch.object(host_mod, 'has_view', return_value=True), \
                    mock.patch.object(ui_access, 'mirror_of', return_value=mirror), \
                    mock.patch.object(POPT_CFG, 'get_port_CFGs', side_effect=AssertionError('local config read')), \
                    mock.patch.object(ui_access, 'client_of', return_value=mock.Mock(role='admin')), \
                    mock.patch.object(host_mod, 'DwMonitorHost') as host:
                self.assertIs(host_mod.build(gui, None, None, {}, str), host.return_value)
                self.assertEqual(host.call_args[0][3](), PORTS_STATION)     # the mirror's (admin)
                self.assertIsInstance(host.call_args[0][4](), RemoteDwSource)


class _Mirror:
    def __init__(self):
        self.reads = 0

    def get_port_CFGs(self):
        self.reads += 1
        return dict(PORTS_STATION)


@unittest.skipUnless(host_mod.has_view(), 'view of DEV-Direwolf not merged')
class TestLocal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_ports_from_the_mirror(self):
        from cfg.popt_config import POPT_CFG
        top = tk.Toplevel(self.root)
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        pw = ttk.PanedWindow(top, orient='vertical')
        pw.pack(fill='both', expand=True)
        text = tk.Text(pw, height=4)
        pw.add(text, weight=1)
        pw.add(ttk.Frame(pw, height=70), weight=0)
        gui = mock.MagicMock(channel_index=0)
        gui._popt_handler.get_ext_process.return_value = None
        mirror = _Mirror()
        with mock.patch.object(ui_access, 'mirror_of', return_value=mirror) as of, \
                mock.patch.object(POPT_CFG, 'get_port_CFGs', side_effect=AssertionError('local config read')):
            host = host_mod.build(gui, pw, text, {}, str)
            self.assertIsNotNone(host)
            self.addCleanup(host.stop)
            for _ in range(3):
                top.update()
            of.assert_called_with(gui)
            self.assertGreater(mirror.reads, 0)
            self.assertTrue(host.shown)         # the station has a Direwolf port, this computer none


if __name__ == '__main__':
    unittest.main()
