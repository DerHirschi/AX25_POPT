import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""CORE>GUI-54 (KOORDINATION>CORE-238, found by DEV-Handbuch): the DX mode window always said "DX mode not
available" - it took the snapshot dx_state only as a dict, and the local client hands snapshots frozen
(core/ui_port/plain.freeze: MappingProxyType, lists as tuples). Now any Mapping. The facade fake of the window tests
answered plain dicts, so it was never seen: here the same fake answers frozen, as the real client does, and one test
reads dx_state through the real LocalClient."""
import gc
import threading
import tkinter as tk
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from dx_facade_fake import DxFacade
from test_dx_mode_gui import FakeDx


class FrozenFacade(DxFacade):
    """ answers as the real local client: frozen """
    def query(self, name, /, **args):
        return freeze(super().query(name, **args))


class TestRealClientFreezes(unittest.TestCase):
    """ the reason: dx_state over the real LocalClient is a MappingProxyType (the fake must match it) """
    def test_dx_state_comes_frozen(self):
        import core.ui_port.dx_port  # noqa: F401  (registers dx_state)
        from core.ui_port import LocalClient
        from test_ui_port_s2_facade import fake_core, tasker_round
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        dx = FakeDx()
        core.get_dx_mode = lambda: dx
        client = LocalClient(core, role='admin')
        self.addCleanup(client.close)
        tasker_round(core)
        tasker_round(core)                                                  # the snapshot is built
        state = client.query('dx_state')
        self.assertIsInstance(state, MappingProxyType)
        self.assertNotIsInstance(state, dict)
        self.assertTrue(state['available'])


class TestWindowReadsFrozen(unittest.TestCase):
    def open(self, frozen=True):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.dx = FakeDx()
        self.ui = (FrozenFacade if frozen else DxFacade)(self.dx, port_ids=(1, 2))
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(dx_mode_win=None),
                                   get_ui_client=lambda: self.ui)
        cfgs = {1: {'parm_PortName': 'VHF'}, 2: {'parm_PortName': 'UHF'}}
        for p in (mock.patch('automation.dx_mode_view._is_radio', return_value=True),
                  mock.patch('gui.automation.guiDxMode.mirror_of',
                             lambda owner: SimpleNamespace(get_port_CFG_fm_id=lambda port_id: cfgs[port_id],
                                                           get_dx_mode_cfg=lambda: freeze(self.dx.cfg())))):
            p.start()
            self.addCleanup(p.stop)
        from gui.automation.guiDxMode import DxModeWin
        self.win = DxModeWin(root_win)
        self.root.update()
        return self.win

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.root.destroy()
            del self.win
            gc.collect()

    def test_available_with_a_frozen_snapshot(self):
        win = self.open()
        na = win._getTabStr('dx_na')
        self.assertIsNotNone(win._dx_state())
        self.assertNotEqual(win._state.get(), na)                           # not 'not available'
        self.assertNotIn('disabled', win._btn_start.state())               # it can start

    def test_frozen_cfg_read(self):
        win = self.open()
        from gui.automation.guiDxMode import DxModeWin
        cfg = DxModeWin._dx_cfg(SimpleNamespace(get_dx_mode_cfg=lambda: MappingProxyType({'max_min': 30})))
        self.assertEqual(cfg, {'max_min': 30})
        self.assertIsInstance(cfg, dict)                                    # a plain copy for the window
        self.assertEqual(DxModeWin._dx_cfg(SimpleNamespace(get_dx_mode_cfg=lambda: None)), {})
        self.assertIsNotNone(win)

    def test_no_dx_mode_still_not_available(self):
        win = self.open()
        self.ui.dx = None                                                   # the core has no DX mode
        win._refresh(reschedule=False)
        self.assertEqual(win._state.get(), win._getTabStr('dx_na'))


if __name__ == '__main__':
    unittest.main()
