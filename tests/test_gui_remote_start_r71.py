"""R71 (N183): `PoPT.py --remote` - the connect dialog first, then the main window on the network client without a
core of this process (popt_handler None, SECURITY-449), next to a local PoPT (no instance lock). Against a fake
client; values invented (calls MD<n>xxx, addresses 192.0.2.x, ports 10093+n). Tk part needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import io
import os
import sys
import tempfile
import tkinter as tk
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

import PoPT
from cfg.string_tab_remote import STR_TABLE_REMOTE
from gui.remote_connect import connect_dialog as cd
from gui.remote_connect import connect_model as cm
from gui.remote_connect import remote_start as rs
from gui.remote_connect.remote_boot import RemoteBoot
from tests.test_gui_remote_connect_r71 import FakeClient
from tests.display_ok import display_ok

PW = 'Zx9-test-only-q7'
PROF = {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'}


def tr(key):
    return STR_TABLE_REMOTE[key][1]


class TestArgument(unittest.TestCase):
    def test_parsed_and_in_the_help(self):
        self.assertTrue(PoPT.parse_args(['--remote']).remote)
        self.assertFalse(PoPT.parse_args([]).remote)
        self.assertEqual(PoPT.parse_args(['--remote-lock', 'on']).remote_lock, 'on')
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            PoPT.parse_args(['--help'])
        self.assertIn('--remote ', out.getvalue())
        self.assertIn('remote GUI', out.getvalue())

    def test_main_runs_it_without_instance_lock_and_core(self):
        lock = MagicMock(side_effect=AssertionError('no instance lock for --remote'))
        with patch.object(PoPT, 'GUI', True), patch('core.instance_lock.InstanceLock', lock), \
                patch.object(PoPT, 'init_dir_struct') as dirs, patch.object(PoPT, '_run_locked') as locked, \
                patch('gui.xft_emoji_guard.apply'), patch.object(rs, 'run_remote', return_value=0) as run:
            self.assertEqual(PoPT.main(['--remote']), 0)
        run.assert_called_once_with()
        dirs.assert_called_once()
        locked.assert_not_called()
        lock.assert_not_called()

    def test_not_with_nogui_or_a_tool(self):
        for argv in (['--remote', '--nogui'], ['--remote', '--export-cfg', 'x.json']):
            err = io.StringIO()
            with patch.object(PoPT, 'GUI', True), patch.object(rs, 'run_remote') as run, \
                    patch('gui.xft_emoji_guard.apply'), patch.object(PoPT, '_run_locked') as locked, \
                    redirect_stderr(err), self.assertLogs('PoPT', level='ERROR'):
                self.assertEqual(PoPT.main(argv), 2, argv)
            run.assert_not_called()
            locked.assert_not_called()
            self.assertIn('--remote', err.getvalue())


class TestRun(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = cm.ProfileStore(os.path.join(self.dir.name, cm.FILE_NAME))
        self.client = FakeClient()
        self.windows = []

    def window(self, popt_handler, core_boot=None):
        self.windows.append((popt_handler, core_boot))

    def run_it(self, got, factory=FakeClient):
        return rs.run_remote(factory=factory, tr=tr, store=self.store, ask=lambda *_a: got, window=self.window)

    def test_window_on_the_client_without_a_core(self):
        self.assertEqual(self.run_it((self.client, {'role': 'operator'}, PROF)), rs.RC_OK)
        handler, boot = self.windows[0]
        self.assertIsNone(handler)                              # SECURITY-449: no popt_handler
        self.assertIsInstance(boot, RemoteBoot)
        self.assertIs(boot.make_client(), self.client)
        self.assertIs(boot.factory, FakeClient)
        self.assertEqual((boot.session.role, boot.session.profile['call']), ('operator', 'MD2ABC'))
        self.assertEqual(self.client.closed, 1)                 # the window ended: logged out in any case

    def test_cancelled_starts_nothing(self):
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertEqual(self.run_it(None), rs.RC_OK)
        self.assertEqual(self.windows, [])
        self.assertIn('nothing started', '\n'.join(logs.output))

    def test_window_error_still_logs_out(self):
        def broken(*_a, **_k):
            raise RuntimeError('window')
        with self.assertRaises(RuntimeError):
            rs.run_remote(factory=FakeClient, tr=tr, store=self.store, ask=lambda *_a: (self.client, {}, PROF),
                          window=broken)
        self.assertEqual(self.client.closed, 1)

    def test_version_without_network_client(self):
        with patch.object(rs, 'net_factory', return_value=None), patch.object(rs, 'no_client') as said:
            self.assertEqual(rs.run_remote(tr=tr, store=self.store, ask=lambda *_a: 1 / 0, window=self.window),
                             rs.RC_NO_CLIENT)
        said.assert_called_once()
        self.assertEqual(self.windows, [])

    def test_net_factory(self):
        with patch.dict(sys.modules, {'core.ui_port.net.client': None}):
            self.assertIsNone(rs.net_factory())
        fake = MagicMock(NetClient='the class')
        with patch.dict(sys.modules, {'core.ui_port.net.client': fake}):
            self.assertEqual(rs.net_factory(), 'the class')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestAskLogin(unittest.TestCase):
    def setUp(self):
        try:
            probe = tk.Tk()
            probe.update_idletasks()   # R83 Mac: an event round before destroy (Tk 9 aqua, showRootWindow)
            probe.destroy()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = cm.ProfileStore(os.path.join(self.dir.name, cm.FILE_NAME))
        self.addCleanup(setattr, cd, '_OPEN', None)

    def drive(self, action):
        real = cd.open_dialog

        def opened(*a, **kw):
            dlg = real(*a, **kw)
            self.transient = dlg.transient()
            dlg.after(10, lambda: action(dlg))
            return dlg
        return patch.object(cd, 'open_dialog', opened)

    def test_logged_in(self):
        def fill(dlg):
            dlg._host.set('192.0.2.5')
            dlg._port.set('10094')
            dlg._tls.set(True)
            dlg._call.set('MD2ABC')
            dlg._pw.insert(0, PW)
            dlg.send()
        made = []

        def factory(*args):
            made.append(FakeClient(*args, answer=(True, '', {'role': 'admin'})))
            return made[-1]
        with self.drive(fill):
            got = rs.ask_login(factory, tr, self.store)
        self.assertIs(got[0], made[0])
        self.assertEqual((got[1]['role'], got[2]['call']), ('admin', 'MD2ABC'))
        self.assertEqual(str(self.transient), '')               # the root is hidden: a free dialog, visible
        self.assertIsNone(cd._OPEN)

    def test_cancelled(self):
        with self.drive(lambda dlg: dlg.destroy()):
            self.assertIsNone(rs.ask_login(FakeClient, tr, self.store))


if __name__ == '__main__':
    unittest.main()
