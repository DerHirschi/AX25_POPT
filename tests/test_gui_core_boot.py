"""Fern-GUI S2 (KOORDINATION>GUI-177, B6): gui/guiMain/core_boot.py is the one place of the Tk window that holds the
live core - start, tasker drive, UI event bus, end - and only with the names of BOOT_NAMES, at a fixed count of the
S2 ratchet. The window closes over it: ports held by command in the last core rounds (capped), then close_popt in
its own thread. Calls MD1xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import test_ui_port_arch_s2 as arch
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core, tasker_round
from core.ui_port.client import LocalClient
from gui.guiMain import core_boot as cb
from gui.guiMain import guiMain
from gui.guiMain.ui_events_tk import TkUiCollector

BOOT_FILE = 'gui/guiMain/core_boot.py'
# the fixed cap of the S2 ratchet for core_boot.py: the BOOT_NAMES, the client / close thread handed the handler and
# the config save of a window without UI client (KOORDINATION>GUI-181)
BOOT_CAP = {'POPT_CFG_write': 1, 'live_handed': 3, 'popt_handler': 8}    # R81: gui_detached (PLAN-HEADLESS)


class Core:
    """ the handler as core_boot sees it: what it was asked, in order """

    def __init__(self, end=False, round_s=0.0, fail=None):
        self.calls, self.end, self.round_s, self.fail = [], end, round_s, fail
        self.events, self.coord = object(), object()

    def get_ui_events(self):
        return self.events

    def get_shutdown_coordinator(self):
        return self.coord

    def set_gui(self, gui):
        self.calls.append(('set_gui', gui))

    def popt_core_task(self):
        self.calls.append(('round',))
        if self.fail is not None:
            raise self.fail
        if self.round_s:
            time.sleep(self.round_s)

    def get_ph_end(self):
        return self.end

    def close_sound_PH(self):
        self.calls.append(('sound',))

    def close_popt(self):
        self.calls.append(('close_popt', threading.current_thread().name))


class TestCoreBoot(unittest.TestCase):
    def test_start_and_drive(self):
        core = Core()
        boot = cb.CoreBoot(core)
        self.assertIs(boot.ui_events(), core.events)
        self.assertIs(boot.shutdown_coordinator(), core.coord)
        boot.attach('win')
        self.assertTrue(boot.core_round())
        self.assertFalse(boot.ended())
        core.end = True
        self.assertTrue(boot.ended())
        self.assertEqual(core.calls, [('set_gui', 'win'), ('round',)])
        self.assertFalse(hasattr(boot, 'core'))      # R65: the handler is never handed out (get_PH_mainGUI gone)

    def test_a_core_without_them(self):
        boot = cb.CoreBoot(SimpleNamespace())
        self.assertIsNone(boot.ui_events())
        self.assertIsNone(boot.shutdown_coordinator())
        self.assertFalse(boot.core_round())
        self.assertEqual(boot.last_rounds(lambda: False), 1)     # no core round: nothing to wait for

    def test_the_client_is_the_core_s(self):
        core = fake_core()
        client = cb.CoreBoot(core).make_client()
        self.addCleanup(client.close)
        self.assertIsInstance(client, LocalClient)

    def test_last_rounds_until_done(self):
        core = Core()
        seen = []
        n = cb.CoreBoot(core).last_rounds(lambda: len(seen) >= 2, drain=lambda: seen.append(1))
        self.assertEqual(n, 2)
        self.assertEqual(core.calls, [('round',), ('round',)])

    def test_last_rounds_capped_in_rounds(self):
        core = Core()
        self.assertEqual(cb.CoreBoot(core).last_rounds(lambda: False), cb.LAST_ROUNDS)
        self.assertEqual(len(core.calls), cb.LAST_ROUNDS)

    def test_last_rounds_capped_in_time(self):
        core = Core(round_s=0.05)
        start = time.monotonic()
        n = cb.CoreBoot(core).last_rounds(lambda: False, rounds=1000, max_s=0.12)
        self.assertLess(time.monotonic() - start, 0.5)
        self.assertLessEqual(n, 4)
        self.assertGreaterEqual(n, 2)

    def test_a_failing_round_ends_them_and_the_end_goes_on(self):
        core = Core(fail=RuntimeError('broken'))
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(cb.CoreBoot(core).last_rounds(lambda: False), 1)
        self.assertIn('broken', '\n'.join(logs.output))

    def test_save_without_client(self):
        with mock.patch('cfg.popt_config.POPT_CFG.request_save') as save:
            cb.CoreBoot(Core()).save_without_client()
        save.assert_called_once_with()

    def test_window_without_client_saves_over_core_boot(self):
        """ save_all declined (quitting), no UI client: the save goes to core_boot, nothing is lost """
        from gui.guiMain.ui_events_tk import TkUiCollector
        boot = mock.Mock()
        gui = SimpleNamespace(ui_client=None, core_boot=boot, add_save_all_data_task=lambda: False)
        collector = TkUiCollector.__new__(TkUiCollector)
        collector._gui = gui
        collector._ev_save_all({})
        boot.save_without_client.assert_called_once_with()
        gui.core_boot = None
        with self.assertLogs('PoPT', level='ERROR'):
            collector._ev_save_all({})

    def test_close_popt_in_its_own_thread(self):
        core = Core()
        boot = cb.CoreBoot(core)
        boot.close_sound()
        thread = boot.close_core()
        thread.join(2.0)
        self.assertEqual(core.calls, [('sound',), ('close_popt', 'close_popt')])


def _handler_names(tree) -> set:
    """ every name used on self._popt_handler: attributes and getattr(self._popt_handler, 'x') """
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) \
                and node.value.attr == '_popt_handler':
            names.add(node.attr)
        if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'getattr' and len(node.args) >= 2 \
                and getattr(node.args[0], 'attr', '') == '_popt_handler' and isinstance(node.args[1], ast.Constant):
            names.add(node.args[1].value)
    return names


class TestOnlyTheBootNames(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(arch.ROOT, BOOT_FILE), encoding='utf-8') as f:
            self.tree = ast.parse(f.read())

    def test_core_boot_uses_exactly_the_list(self):
        self.assertEqual(_handler_names(self.tree), set(cb.BOOT_NAMES))

    def test_the_rest_of_gui_does_not(self):
        """ start, round, end of the core nowhere else in gui/ (set_gui is also CfgMirror's: left out here) """
        only_boot = set(cb.BOOT_NAMES) - {'set_gui'}
        found = []
        for dirpath, dirnames, filenames in os.walk(os.path.join(arch.ROOT, 'gui')):
            dirnames[:] = [d for d in dirnames if d != '__pycache__']
            for fn in filenames:
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, arch.ROOT).replace(os.sep, '/')
                if not fn.endswith('.py') or rel == BOOT_FILE:
                    continue
                with open(path, encoding='utf-8', errors='replace') as f:
                    tree = ast.parse(f.read(), filename=rel)
                for node in ast.walk(tree):
                    name = node.attr if isinstance(node, ast.Attribute) else None
                    if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'getattr' \
                            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                        name = node.args[1].value
                    if name in only_boot:
                        found.append(f'{rel}:{node.lineno} {name}')
        self.assertEqual(found, [])

    def test_fixed_cap_in_the_ratchet(self):
        """ the count of core_boot.py is BOOT_CAP: in the baseline and in gui/ as it is - a new use of the core
            here is red even when the baseline is written again """
        self.assertEqual(arch.load_baseline().get(BOOT_FILE), BOOT_CAP)
        self.assertEqual(arch.scan().get(BOOT_FILE), BOOT_CAP)


class TestClosing(unittest.TestCase):
    def world(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_jobs._ensure_worker = lambda *_a: None
        held = []
        core.port_manager.block_all_ports = held.append
        core.popt_core_task = lambda: tasker_round(core)
        gui = guiMain.PoPT_GUI_Main.__new__(guiMain.PoPT_GUI_Main)
        gui.core_boot = cb.CoreBoot(core)
        gui.ui_client = LocalClient(core, role='admin')
        self.addCleanup(gui.ui_client.close)
        gui.ui_collector = TkUiCollector(gui, core.ui_events)
        return gui, core, held

    def test_ports_held_in_the_last_core_rounds(self):
        gui, core, held = self.world()
        rounds = []
        real = gui.core_boot.last_rounds
        gui.core_boot.last_rounds = lambda *a, **k: rounds.append(real(*a, **k)) or rounds[-1]
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertTrue(gui._block_ports_for_closing())
        self.assertEqual(held, [1])                                 # port manager, not the security center
        self.assertLess(rounds[0], cb.LAST_ROUNDS)                  # its job_done ended the rounds
        self.assertEqual(gui.ui_collector.job_waiters, {})

    def test_refused_command_no_rounds(self):
        gui, core, held = self.world()
        gui.ui_client = None
        gui.core_boot.last_rounds = mock.Mock()
        self.assertFalse(gui._block_ports_for_closing())
        gui.core_boot.last_rounds.assert_not_called()
        self.assertEqual(held, [])

    def test_without_collector_one_round(self):
        gui, core, held = self.world()
        gui.ui_collector = None
        self.assertFalse(gui._block_ports_for_closing())        # ran, but no job_done to say so
        self.assertEqual(held, [1])


if __name__ == '__main__':
    unittest.main()
