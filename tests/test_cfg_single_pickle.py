import cli  # noqa: F401  (import order: avoids circular imports)
"""
KOORDINATION>CONFIG-24 (V1 of DEV-Config/ANALYSE_AUTOSAVE_ZEIT.md): the main config is pickled
once per autosave and once at shutdown. With GUI the GUI task requests the save after its state
(K2 part C); then the core does not request it a second time. Without GUI the core saves as before.
"""
import inspect
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import popt_config
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core import popt_core
from core.ui_port import UiClient, UiEvents
from ui_tk_fakes import tk_subscribe
from gui.guiMain import guiMain

WAIT = 30


def fake_core(gui, subscribed=False):
    """ subscribed: the window collects UI events (S1 U3: autosave reaches it as 'save_all' through the
    window's collector); not subscribed: no window, or close_popt already unsubscribed it """
    mh = SimpleNamespace(**{name: (lambda: None) for name in (
        'save_mh_data', 'save_PortStat', 'save_conn_hist', 'save_pacman_data', 'save_netplan_data')})
    core = SimpleNamespace(_mh=mh, _gui=gui, _mcast_server=SimpleNamespace(mcast_save_cfgs=lambda: None))
    if subscribed:
        core.ui_events = UiEvents()
        core._ui_tk_sub = tk_subscribe(core.ui_events, gui)
    return core


class _SaveClient(UiClient):
    """ Fern-GUI S2: the window saves with the command cfg.save over its client; it requests the save like the
    real command (core/ui_port/cfg_port._cfg_save) """
    def call(self, name, /, **args):
        # cfg.save: the window's own save; core.save_declined: the window declined, the core (not closing)
        # requests the save itself (core.popt_core.ui_save_declined)
        assert name in ('cfg.save', 'core.save_declined'), name
        popt_config.POPT_CFG.request_save()
        return 1


def fake_gui(quitting=False, queue=None):
    gui = SimpleNamespace(
        ui_client=_SaveClient(),
        _quit=quitting,
        _GuiTasker=SimpleNamespace(add_tasker_q=lambda fnc, *_a: queue.append(fnc) if queue is not None else None),
        monFrame=SimpleNamespace(sysMsg_to_monitor_task=lambda _t: None),
        _save_pacman=lambda: None, _save_GUIvars=lambda: None, _save_pw_pos=lambda: None,
        guiChannels=SimpleNamespace(save_Channel_Vars=lambda: None),
    )
    gui.add_save_all_data_task = lambda: guiMain.PoPT_GUI_Main.add_save_all_data_task(gui)
    gui.save_all_data = lambda save_cfg=True: guiMain.PoPT_GUI_Main.save_all_data(gui, save_cfg)
    return gui


class SavePoptDataTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(popt_core, 'USER_DB', SimpleNamespace(save_data=lambda: None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []
        for module in (popt_core, guiMain):
            p = mock.patch.object(module.POPT_CFG, 'request_save',
                                  side_effect=lambda: self.calls.append('save'))
            p.start()
            self.addCleanup(p.stop)

    def autosave(self, gui, subscribed=None):
        if subscribed is None:
            subscribed = gui is not None
        popt_core.PoPTCore.save_popt_data(fake_core(gui, subscribed))

    def test_headless_saves(self):
        self.autosave(None)
        self.assertEqual(self.calls, ['save'])

    def test_with_gui_pickled_once_after_gui_state(self):
        queue = []
        gui = fake_gui(queue=queue)
        self.autosave(gui)
        self.assertEqual(self.calls, [])                    # core leaves it to the GUI task
        self.assertEqual(len(queue), 1)
        queue[0]()                                          # GUI tasker runs save_all_data
        self.assertEqual(self.calls, ['save'])

    def test_gui_quitting_core_saves(self):
        self.autosave(fake_gui(quitting=True))          # the window declines: its collector requests it once
        self.assertEqual(self.calls, ['save'])

    def test_older_gui_without_answer_core_saves(self):
        # no UI client: the save goes over the window's core_boot (KOORDINATION>GUI-181)
        from gui.guiMain.core_boot import CoreBoot
        gui = SimpleNamespace(add_save_all_data_task=lambda: None, core_boot=CoreBoot(None))
        self.autosave(gui)
        self.assertEqual(self.calls, ['save'])

    def test_window_not_collecting_core_saves(self):
        self.autosave(fake_gui(), subscribed=False)     # close_popt unsubscribed the window before its save
        self.assertEqual(self.calls, ['save'])

    def test_shutdown_with_gui_once(self):
        gui = fake_gui()
        guiMain.PoPT_GUI_Main.save_all_data(gui, save_cfg=False)    # _destroy_win
        gui._quit = True
        self.autosave(gui, subscribed=False)                        # close_popt unsubscribes, then saves
        self.assertEqual(self.calls, ['save'])

    def test_destroy_win_does_not_request_save(self):
        src = inspect.getsource(guiMain.PoPT_GUI_Main._destroy_win)
        self.assertIn('self.save_all_data(save_cfg=False)', src)


class ShutdownWritesOnceTest(TmpDataDirMixin, unittest.TestCase):
    """ Real Main_CFG: autosave request + close_saves() write the main file exactly once. """
    def test_headless_shutdown_writes_once(self):
        cfg = Main_CFG()
        writes = []
        real = popt_config.write_file_atomic

        def spy(path, fn, *args, **kwargs):
            if path == CFG_data_path + CFG_MAIN_data_file:
                writes.append(threading.current_thread().name)
            return real(path, fn, *args, **kwargs)

        with mock.patch.object(popt_config, 'write_file_atomic', spy):
            cfg.request_save()                  # save_popt_data() in close_popt()
            self.assertTrue(cfg.close_saves(timeout=WAIT))
        self.assertEqual(writes, ['CFG-Writer'])


if __name__ == '__main__':
    unittest.main()
