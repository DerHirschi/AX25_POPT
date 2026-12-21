"""
Contract test for port drivers with reconfigure(new_cfg) (T2, see PortManager.apply_port_cfg).

Not collected by itself (no test_ prefix). A driver test inherits the mixin together with
unittest.TestCase and fills in three hooks:

    class TestTelnetReconfigure(ReconfigureContract, unittest.TestCase):
        def make_port(self):              -> running port object (fake sockets, no real I/O)
        def live_change(self, cfg):       -> copy of cfg with a change the port takes over live
        def restart_change(self, cfg):    -> copy of cfg with a change that needs a restart,
                                             or None if the driver has no such key

The contract (PortManager.apply_port_cfg docstring):
- reconfigure() runs in the Tk thread: it answers quickly and never blocks;
- the answer is 'live', 'reopen' or 'new_object';
- 'live': the port stores the new config itself, so the same config again is 'none';
- 'reopen'/'new_object': nothing is changed, the caller restarts the port.

Tk-free, stdlib only (Python >= 3.8).
"""
import copy
import threading
import time
import types
from unittest import mock

from core.port_manager import (PortManager, changed_port_keys, PORT_CFG_LIVE, PORT_CFG_NONE,
                               PORT_CFG_REINIT)

RECONFIGURE_ANSWERS = ('live', 'reopen', 'new_object')
RECONFIGURE_MAX_S = 0.2         # "does not block": generous for slow test hosts


class ReconfigureContract:
    port_id = 0

    # == Hooks for the driver test
    def make_port(self):
        raise NotImplementedError

    def live_change(self, cfg: dict) -> dict:
        raise NotImplementedError

    def restart_change(self, cfg: dict):
        return None

    # == Helpers
    def _port_and_cfg(self):
        port = self.make_port()
        cfg = getattr(port, '_port_cfg', None)
        self.assertIsInstance(cfg, dict, "the port keeps the config it runs with in _port_cfg")
        if hasattr(self, 'addCleanup') and hasattr(port, 'close'):
            self.addCleanup(self._close_quietly, port)
        return port, cfg

    @staticmethod
    def _close_quietly(port):
        try:
            port.close()
        except Exception:
            pass

    def _apply(self, port, new_cfg):
        pm = types.SimpleNamespace(ax25_ports={self.port_id: port})
        pm._apply_display_keys = PortManager._apply_display_keys
        with mock.patch('core.port_manager.POPT_CFG.get_port_CFG_fm_id', return_value=new_cfg):
            return PortManager.apply_port_cfg(pm, self.port_id)

    def _timed(self, fnc, *args):
        t0 = time.monotonic()
        res = fnc(*args)
        return res, time.monotonic() - t0

    # == Contract
    def test_contract_live_change(self):
        port, cfg = self._port_and_cfg()
        new_cfg = self.live_change(copy.deepcopy(cfg))
        self.assertTrue(changed_port_keys(cfg, new_cfg), "live_change() must change something")
        res, secs = self._timed(port.reconfigure, copy.deepcopy(new_cfg))
        self.assertEqual(res, 'live')
        self.assertLess(secs, RECONFIGURE_MAX_S, "reconfigure() must not block (Tk thread)")
        self.assertEqual(changed_port_keys(port._port_cfg, new_cfg), set(),
                         "after 'live' the port runs with the new config")

    def test_contract_live_then_none_via_port_manager(self):
        port, cfg = self._port_and_cfg()
        new_cfg = self.live_change(copy.deepcopy(cfg))
        self.assertEqual(self._apply(port, copy.deepcopy(new_cfg)), PORT_CFG_LIVE)
        self.assertEqual(self._apply(port, copy.deepcopy(new_cfg)), PORT_CFG_NONE)

    def test_contract_restart_change_changes_nothing(self):
        port, cfg = self._port_and_cfg()
        new_cfg = self.restart_change(copy.deepcopy(cfg))
        if new_cfg is None:
            self.skipTest('driver has no change that needs a restart')
        before = copy.deepcopy(port._port_cfg)
        res, secs = self._timed(port.reconfigure, copy.deepcopy(new_cfg))
        self.assertIn(res, ('reopen', 'new_object'))
        self.assertLess(secs, RECONFIGURE_MAX_S, "reconfigure() must not block (Tk thread)")
        self.assertEqual(port._port_cfg, before, "no change before the restart")
        self.assertEqual(self._apply(port, copy.deepcopy(new_cfg)), PORT_CFG_REINIT)

    def test_contract_answer_from_other_thread(self):
        # the port loop runs in its own thread; reconfigure must also work while it runs
        port, cfg = self._port_and_cfg()
        new_cfg = self.live_change(copy.deepcopy(cfg))
        out = []
        th = threading.Thread(target=lambda: out.append(port.reconfigure(copy.deepcopy(new_cfg))))
        th.start()
        th.join(2)
        self.assertFalse(th.is_alive(), "reconfigure() hangs")
        self.assertIn(out[0], RECONFIGURE_ANSWERS)
