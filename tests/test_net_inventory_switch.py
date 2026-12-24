import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Lücken-Audit R42 B7 (KOORDINATION>USERDB-27): the network inventory can be switched on - settings page 'Network
inventory' (master switch, sources), saving starts/stops/restarts it at once in the background. Factory value
stays off. Calls invented (MD<n>xxx)."""
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.net_inventory_cfg import getNew_net_inventory_cfg
from cfg.string_tab_userdb import STR_TABLE_USERDB
from core.net_inventory import runtime
from tests.test_net_inventory_runtime import FakeCfg, FakeHandler


class _Inv:
    def __init__(self, cfg, running=True):
        self.cfg, self.running, self.stopped = cfg, running, 0

    def summary(self):
        return {'running': self.running}

    def stop(self):
        self.stopped += 1


class RestartTest(unittest.TestCase):
    def restart(self, raw, current):
        shutdown = mock.Mock()
        with mock.patch('cfg.popt_config.POPT_CFG', FakeCfg(raw)), \
                mock.patch.object(runtime, 'start_net_inventory', return_value='NEW') as start:
            out = runtime.restart_net_inventory(FakeHandler(db=mock.Mock()), current, shutdown)
        return out, start, shutdown

    def test_switch_on_starts(self):
        out, start, _ = self.restart({'enabled': True}, None)
        self.assertEqual('NEW', out)
        start.assert_called_once()

    def test_unchanged_and_running_is_kept(self):
        with mock.patch('cfg.popt_config.POPT_CFG', FakeCfg({'enabled': True})):
            cfg = runtime.read_cfg()
        inv = _Inv(cfg)
        out, start, shutdown = self.restart({'enabled': True}, inv)
        self.assertIs(inv, out)
        self.assertEqual(0, inv.stopped)
        start.assert_not_called()

    def test_changed_sources_restart(self):
        with mock.patch('cfg.popt_config.POPT_CFG', FakeCfg({'enabled': True})):
            inv = _Inv(runtime.read_cfg())
        out, start, shutdown = self.restart({'enabled': True, 'src_mh': False}, inv)
        self.assertEqual((1, 'NEW'), (inv.stopped, out))
        shutdown.unregister.assert_called_once_with('net_inventory')

    def test_switch_off_stops(self):
        inv = _Inv(getNew_net_inventory_cfg())
        with mock.patch.object(runtime, 'start_net_inventory', wraps=runtime.start_net_inventory):
            out, _start, shutdown = self.restart({'enabled': False}, inv)
        self.assertEqual(1, inv.stopped)
        shutdown.unregister.assert_called_once_with('net_inventory')

    def test_two_quick_reloads_never_run_two_inventories(self):
        """ USERDB-38: the second reload waits for the first and sees the inventory it started """
        from core.popt_core import PoPTCore
        core = SimpleNamespace(_net_inventory=None, _shutdown=None)
        started, seen, gate = [], [], threading.Event()

        def fake(handler, current, shutdown):
            seen.append(current)
            if not started:
                gate.wait(2)            # the first one is slow (stop with the last tick)
            started.append('INV%d' % len(started))
            return started[-1]
        with mock.patch.object(runtime, 'restart_net_inventory', fake):
            t1 = PoPTCore.reload_net_inventory(core)
            t2 = PoPTCore.reload_net_inventory(core)
            gate.set()
            t1.join(5)
            t2.join(5)
        self.assertEqual([None, 'INV0'], seen)
        self.assertEqual('INV1', core._net_inventory)

    def test_core_reload_runs_in_a_thread(self):
        from core.popt_core import PoPTCore
        seen = {}

        def fake(handler, current, shutdown):
            seen['thread'] = threading.current_thread().name
            return 'INV'
        core = SimpleNamespace(_net_inventory=None, _shutdown='SD')
        with mock.patch.object(runtime, 'restart_net_inventory', fake):
            PoPTCore.reload_net_inventory(core).join(5)
        self.assertEqual(('NetInventoryReload', 'INV'), (seen['thread'], core._net_inventory))
        self.assertTrue(PoPTCore.net_inventory_running(SimpleNamespace(_net_inventory=_Inv({}))))
        self.assertFalse(PoPTCore.net_inventory_running(SimpleNamespace(_net_inventory=None)))


class _Store:
    def __init__(self):
        self.cfg = getNew_net_inventory_cfg()

    def get_net_inventory_cfg(self):
        return dict(self.cfg)

    def set_net_inventory_cfg(self, cfg):
        self.cfg = dict(cfg)


class PageTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_factory_off_switch_on_saves_and_reloads(self):
        from gui.settings import guiNetInventorySettings as page_mod
        store = _Store()
        import core.net_inventory.ui_port  # noqa: F401  (registers netinv.*)
        from settings_fake import answer_jobs, settings_owner
        # R56: the page reaches the core over netinv.running / netinv.reload (stub core, tests/settings_fake.py)
        ph = SimpleNamespace(reload_net_inventory=mock.Mock(return_value=None), net_inventory_running=lambda: False)
        win = settings_owner(reload_net_inventory=ph.reload_net_inventory,
                             net_inventory_running=ph.net_inventory_running)
        with mock.patch.object(page_mod, 'POPT_CFG', store):
            page = page_mod.NetInventorySettings(self.root, win)
            self.assertFalse(page._vars['enabled'].get())                   # factory value stays off
            self.assertFalse(page.has_changes())
            self.assertFalse(page.save_config())
            ph.reload_net_inventory.assert_not_called()
            page._vars['enabled'].set(True)
            page._vars['src_aprs_is'].set(True)
            self.assertTrue(page.has_changes())
            self.assertTrue(page.save_config())
            answer_jobs(win)                                            # the core answered netinv.reload
        self.assertTrue(store.cfg['enabled'] and store.cfg['src_aprs_is'])
        self.assertEqual(getNew_net_inventory_cfg()['pull_s'], store.cfg['pull_s'])  # other values kept
        ph.reload_net_inventory.assert_called_once_with()

    def test_registered_in_the_settings_window(self):
        import inspect
        from gui.settings import guiSettingsMain
        self.assertIn("'net_inventory_settings': NetInventorySettings", inspect.getsource(guiSettingsMain))

    def test_strings_in_eleven_languages(self):
        for key in ('net_inventory_settings', 'ni_enabled', 'ni_sources', 'ni_hint', 'ni_state_on', 'ni_state_off',
                    'ni_src_nr', 'ni_src_mh', 'ni_src_aprs_rf', 'ni_src_aprs_is', 'ni_src_bbs', 'ni_src_conn'):
            self.assertEqual(len(LANG_IND), len(STR_TABLE_USERDB[key]), key)


if __name__ == '__main__':
    unittest.main()
