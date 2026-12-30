"""
GCV-4 (KOORDINATION>CORE-270): a remote admin lifted the start block of --start-blocked with port.unblock_all -
the remote GUI sent it at every start, the core let it through (neither CORE_ONLY nor REMOTE_SYSTEM).

Now: port.unblock_all / port.block_all from the net only for an admin with gui.remote_system; while the start block
holds the release needs confirm=True (the remote GUI asks in a warning dialog) and goes the console's way with its
own audit line 'ports_release_remote' and a notice; a remote window sends nothing at its start or after a port
reinit. Local: unchanged.
"""
import logging
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.ui_port import actions, net_admin  # noqa: E402
from core.ui_port.client import LocalClient, NetSession  # noqa: E402
from core.ui_port.commands import COMMANDS, CommandRefused  # noqa: E402
from test_ui_port_s2_facade import fake_core  # noqa: E402

NAMES = ('port.unblock_all', 'port.block_all')


class Rules(unittest.TestCase):
    """ net_admin: who may send it at all """

    def verdict(self, name, role, switch):
        with mock.patch.object(net_admin, 'remote_system_on', return_value=switch):
            return net_admin.refusal(COMMANDS[name], 'net', role, {}, None)

    def test_admin_needs_the_remote_system_switch(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertTrue(COMMANDS[name].local_only)
                self.assertEqual(self.verdict(name, 'admin', False), net_admin.REMOTE_SYSTEM_TEXT)
                self.assertEqual(self.verdict(name, 'admin', True), '')

    def test_below_admin_never(self):
        for name in NAMES:
            for role in ('viewer', 'operator'):
                with self.subTest(name=name, role=role):
                    self.assertEqual(self.verdict(name, role, True), net_admin.LOCAL_TEXT)

    def test_no_step_up(self):
        """ the user's decision 29.12.: no new step-up rules - the switch, confirm, warning and audit instead """
        for name in NAMES:
            with self.subTest(name):
                self.assertIn(name, net_admin.REMOTE_SYSTEM)
                self.assertNotIn(name, net_admin.STEP_UP)
                self.assertEqual(net_admin.step_up_need(COMMANDS[name], {}, None), '')
        self.assertIn('tncterm.attach', net_admin.STEP_UP)          # the rest of REMOTE_SYSTEM keeps it

    def test_local_unchanged(self):
        for name in NAMES:
            self.assertEqual(net_admin.refusal(COMMANDS[name], 'local', 'admin', {}, None), '')


class Command(unittest.TestCase):
    """ the command itself (after the rules): confirm, the release way, the audit """

    def setUp(self):
        self.core = fake_core()
        self.core.port_manager = SimpleNamespace(unblock_all_ports=mock.Mock(), block_all_ports=mock.Mock())
        self.core._start_block = True
        self.core.release_start_block_remote = mock.Mock(return_value=True)
        self.local = LocalClient(self.core)
        self.admin = NetSession(self.core, 'admin', 'MD3ADM')
        self.audits = []
        sec = SimpleNamespace(audit=lambda *a, **kw: self.audits.append((a, kw)))
        p = mock.patch('core.security.get_security', return_value=sec)
        p.start()
        self.addCleanup(p.stop)

    def test_remote_without_confirm_keeps_the_start_block(self):
        with self.assertRaisesRegex(CommandRefused, 'start-blocked'):
            actions._port_unblock_all(self.core, self.admin.client_id)
        with self.assertRaisesRegex(CommandRefused, 'start-blocked'):
            actions._port_unblock_all(self.core, self.admin.client_id, confirm=1)     # only True itself
        self.core.port_manager.unblock_all_ports.assert_not_called()
        self.core.release_start_block_remote.assert_not_called()
        self.assertTrue(self.core._start_block)

    def test_remote_with_confirm_goes_the_release_way(self):
        actions._port_unblock_all(self.core, self.admin.client_id, confirm=True)
        (rec,), _kw = self.core.release_start_block_remote.call_args
        self.assertEqual((rec.id, rec.account, rec.origin), (self.admin.client_id, 'MD3ADM', 'net'))
        self.core.port_manager.unblock_all_ports.assert_not_called()      # release_start_block_remote does it

    def test_remote_without_start_block_audited(self):
        self.core._start_block = False
        actions._port_unblock_all(self.core, self.admin.client_id)
        self.core.port_manager.unblock_all_ports.assert_called_once_with()
        actions._port_block_all(self.core, self.admin.client_id, 2)
        self.core.port_manager.block_all_ports.assert_called_once_with(2)
        self.assertEqual([(a, kw['by'], kw.get('state')) for a, kw in self.audits],
                         [(('port', 'ports_unblock_remote'), 'MD3ADM', None),
                          (('port', 'ports_block_remote'), 'MD3ADM', 2)])

    def test_local_unchanged_and_not_audited(self):
        self.core._start_block = False
        actions._port_unblock_all(self.core, self.local.client_id)
        actions._port_block_all(self.core, self.local.client_id, 1)
        self.core.port_manager.unblock_all_ports.assert_called_once_with()
        self.core.port_manager.block_all_ports.assert_called_once_with(1)
        self.assertEqual(self.audits, [])

    def test_direct_call_in_this_process_is_local(self):
        """ the dispatcher always gives the client id; only a direct call (settings fakes) has none """
        actions._port_unblock_all(self.core)
        actions._port_block_all(self.core, state=1)
        self.core.port_manager.unblock_all_ports.assert_called_once_with()
        self.core.port_manager.block_all_ports.assert_called_once_with(1)
        self.assertTrue(COMMANDS['port.unblock_all'].with_client and COMMANDS['port.block_all'].with_client)

    def test_unknown_client_refused(self):
        for fn, args in ((actions._port_unblock_all, (True,)), (actions._port_block_all, (1,))):
            with self.assertRaises(CommandRefused):
                fn(self.core, 'net999', *args)
        self.core.port_manager.unblock_all_ports.assert_not_called()
        self.core.port_manager.block_all_ports.assert_not_called()


class Release(unittest.TestCase):
    """ popt_core.release_start_block_remote: as the console's release, its own audit line and a notice """

    def stub(self, block=True):
        from core.popt_core import PoPTCore
        sec = SimpleNamespace(audit=mock.Mock(), notice=mock.Mock(), incoming_mode=lambda: 'allow')
        core = SimpleNamespace(_start_block=block, port_manager=SimpleNamespace(unblock_all_ports=mock.Mock()),
                               get_security=lambda: sec)
        return core, sec, (lambda rec: PoPTCore.release_start_block_remote(core, rec))

    def test_release_audit_notice(self):
        core, sec, release = self.stub()
        rec = SimpleNamespace(id='net7', account='MD3ADM', origin='net')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertTrue(release(rec))
        self.assertFalse(core._start_block)
        core.port_manager.unblock_all_ports.assert_called_once_with()
        sec.audit.assert_called_once_with('port', 'ports_release_remote', by='MD3ADM', login='net7', mode='allow',
                                          opened=True)
        (service, name), kw = sec.notice.call_args
        self.assertEqual((service, name, kw['severity']), ('gui', 'ports_release_remote', 'warn'))
        self.assertIn('MD3ADM', kw['text'])
        self.assertTrue(any('released remotely' in line for line in logs.output))

    def test_without_start_block_nothing(self):
        core, sec, release = self.stub(block=False)
        self.assertFalse(release(SimpleNamespace(id='net7', account='MD3ADM')))
        core.port_manager.unblock_all_ports.assert_not_called()
        sec.audit.assert_not_called()


class RemoteWindow(unittest.TestCase):
    """ point 1: a remote window sends nothing at its start or after a port reinit """

    def test_port_settings_only_the_station_window(self):
        from gui.settings import guiPortSettings as ps
        remote = SimpleNamespace(core_boot=SimpleNamespace(closes_station=False))
        station = SimpleNamespace(core_boot=SimpleNamespace(closes_station=True))
        with mock.patch.object(ps.core_link, 'owner_of', side_effect=lambda w: w):
            self.assertFalse(ps._station_window(remote))
            self.assertTrue(ps._station_window(station))
            self.assertTrue(ps._station_window(SimpleNamespace()))          # no boot object: the old way

    def test_port_settings_reinit_sends_nothing_remote(self):
        from gui.settings import guiPortSettings as ps
        win = SimpleNamespace(core_boot=SimpleNamespace(closes_station=False), _need_GUI_reinit=True,
                              _apply_answers=[], _apply_next=lambda q: None)
        with mock.patch.object(ps.core_link, 'owner_of', side_effect=lambda w: w), \
                mock.patch.object(ps.core_link, 'connected', return_value=True), \
                mock.patch.object(ps.core_link, 'call') as call:
            ps.PortSettingsWin._apply_ports(win, [])
            call.assert_not_called()
            win.core_boot.closes_station = True
            ps.PortSettingsWin._apply_ports(win, [])
            call.assert_called_once_with(win, 'port.unblock_all')

    def test_main_window_start_guarded(self):
        """ the start of guiMain: port.unblock_all only behind closes_station (source check, no Tk) """
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui', 'guiMain',
                            'guiMain.py')
        with open(path, encoding='utf-8') as fh:
            src = fh.read()
        i = src.index("core_call(self, 'port.unblock_all')")
        guard = src.rfind('\n        if ', 0, i)
        self.assertIn("closes_station", src[guard:i])
        self.assertEqual(src.count("'port.unblock_all'"), 1)


if __name__ == '__main__':
    logging.disable(logging.NOTSET)
    unittest.main()
