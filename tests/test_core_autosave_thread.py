"""
KOORDINATION>CORE-25: the hourly autosave held the core tasker 0.3 s (default sizes) to over 4 s (20000 User-DB
entries; DEV-Core measurement 22.12.). MH and User-DB are now written by the thread 'Autosave'; the save at the
end of PoPT stays synchronous and waits for a running autosave.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from cfg.log_helpers import Throttle
from core import popt_core
from core.popt_core import PoPTCore


class _Rec:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = []             # (name, thread name)
        self.gate = None            # threading.Event: slow parts wait for it
        self.fail = set()

    def fnc(self, name, slow=False):
        def run():
            if slow and self.gate is not None:
                assert self.gate.wait(5)
            with self.lock:
                self.calls.append((name, threading.current_thread().name))
            if name in self.fail:
                raise OSError(f'{name} broken')
        return run

    def names(self, thread=None):
        return [n for n, t in self.calls if thread is None or t == thread]


class TestAutosaveThread(unittest.TestCase):
    def setUp(self):
        self.rec = _Rec()
        r = self.rec
        mh = SimpleNamespace(save_mh_data=r.fnc('mh', slow=True), save_PortStat=r.fnc('portstat'),
                             save_conn_hist=r.fnc('conn_hist'), save_pacman_data=r.fnc('pacman'),
                             save_netplan_data=r.fnc('netplan'))
        self.core = SimpleNamespace(_mh=mh, _gui=None, _mcast_server=SimpleNamespace(mcast_save_cfgs=r.fnc('mcast')))
        for target, name, value in ((popt_core, 'USER_DB', SimpleNamespace(save_data=r.fnc('userdb', slow=True))),
                                    (popt_core.POPT_CFG, 'request_save', r.fnc('cfg'))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._join)

    def _join(self):
        if self.rec.gate is not None:
            self.rec.gate.set()
        th = getattr(self.core, '_autosave_thread', None)
        if th is not None:
            th.join(5)
            self.assertFalse(th.is_alive())         # no thread left behind (TK-GC1)

    def save(self, background):
        PoPTCore.save_popt_data(self.core, background=background)

    def test_background_moves_mh_and_userdb_only(self):
        self.save(background=True)
        self.core._autosave_thread.join(5)
        me = threading.current_thread().name
        self.assertEqual(sorted(self.rec.names('Autosave')), ['mh', 'userdb'])
        self.assertEqual(sorted(self.rec.names(me)), ['cfg', 'conn_hist', 'mcast', 'netplan', 'portstat'])  # no 'pacman' (CORE-104)

    def test_end_of_popt_all_in_the_caller(self):
        # counter-check: background=False is the old way, everything in the calling thread
        self.save(background=False)
        self.assertEqual(self.rec.names('Autosave'), [])
        self.assertEqual(len(self.rec.names(threading.current_thread().name)), 7)

    def test_caller_not_held_by_slow_parts(self):
        self.rec.gate = threading.Event()
        self.save(background=True)                 # returns although MH/User-DB wait at the gate
        self.assertNotIn('mh', self.rec.names())
        self.assertIn('cfg', self.rec.names())
        self.rec.gate.set()
        self.core._autosave_thread.join(5)
        self.assertEqual(sorted(self.rec.names('Autosave')), ['mh', 'userdb'])

    def test_second_autosave_skipped_while_busy(self):
        self.rec.gate = threading.Event()
        self.save(background=True)
        first = self.core._autosave_thread
        with self.assertLogs(popt_core.logger, 'WARNING') as cm, \
                mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60)):
            self.save(background=True)
        self.assertIs(self.core._autosave_thread, first)
        self.assertIn('still running', cm.output[0])
        self.rec.gate.set()
        first.join(5)
        self.assertEqual(self.rec.names().count('mh'), 1)

    def test_end_of_popt_waits_for_running_autosave(self):
        self.rec.gate = threading.Event()
        self.save(background=True)
        threading.Timer(0.2, self.rec.gate.set).start()
        with self.assertLogs(popt_core.logger, 'INFO'):
            self.save(background=False)            # waits, then saves again itself
        names = self.rec.names()
        self.assertEqual(names.count('mh'), 2)
        first_mh = [i for i, (n, t) in enumerate(self.rec.calls) if n == 'mh' and t == 'Autosave'][0]
        own_mh = [i for i, (n, t) in enumerate(self.rec.calls) if n == 'mh' and t != 'Autosave'][0]
        self.assertLess(first_mh, own_mh)

    def test_failing_part_does_not_stop_the_other(self):
        self.rec.fail.add('mh')
        with self.assertLogs(popt_core.logger, 'ERROR') as cm:
            self.save(background=True)
            self.core._autosave_thread.join(5)
        self.assertIn('userdb', self.rec.names('Autosave'))
        self.assertIn('autosave of MH failed', cm.output[0])


class TestPacmanNotInCoreAutosave(unittest.TestCase):
    """ CORE-104: gui_pacman belongs to the GUI; the core's autosave never writes it, the stored paths stay """

    def test_stored_paths_stay_in_the_config(self):
        from cfg.popt_config import POPT_CFG
        before = POPT_CFG.get_pacman_data()
        self.addCleanup(lambda: POPT_CFG._config.__setitem__('gui_pacman', before))
        with POPT_CFG._cfg_lock:
            POPT_CFG._config['gui_pacman'] = {1: {'path': ['MD2ABC']}}
        mh = SimpleNamespace(save_mh_data=lambda: None, save_PortStat=lambda: None, save_conn_hist=lambda: None,
                             save_netplan_data=lambda: None,
                             save_pacman_data=lambda: POPT_CFG._config.__setitem__('gui_pacman', {}))
        core = SimpleNamespace(_mh=mh, _gui=None, _mcast_server=SimpleNamespace(mcast_save_cfgs=lambda: None))
        with mock.patch.object(popt_core, 'USER_DB', SimpleNamespace(save_data=lambda: None)), \
                mock.patch.object(popt_core.POPT_CFG, 'request_save'), \
                mock.patch.object(popt_core.PoPTCore, 'data_dir_ok', return_value=True), \
                mock.patch.object(popt_core.PoPTCore, '_ui_save_all', return_value=False):
            popt_core.PoPTCore.save_popt_data(core, background=False)
        self.assertEqual(POPT_CFG.get_pacman_data(), {1: {'path': ['MD2ABC']}})


class TestTaskerUsesBackground(unittest.TestCase):
    def test_core_tasker_autosave_is_background(self):
        import inspect
        from core.core_tasker import PoPTCoreTasker
        src = inspect.getsource(PoPTCoreTasker._save_all_data_task)
        self.assertIn('save_popt_data(background=True)', src)

    def test_close_popt_saves_synchronously(self):
        import inspect
        src = inspect.getsource(PoPTCore.close_popt)
        # since the bug hunt 'storage and rights' a guarded step of close_popt, still without background=True
        self.assertIn("step('save', self.save_popt_data)\n", src)


if __name__ == '__main__':
    unittest.main()
