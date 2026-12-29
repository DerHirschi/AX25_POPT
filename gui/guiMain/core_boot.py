"""
Fern-GUI S2 (KOORDINATION>GUI-177, B6): the one place of the Tk main window that holds the live core - the
bootstrap of PoPT with its window in one process. Only what core and window must do together there:

- start: the UI client (LocalClient), the UI event bus for the window's collector, the shutdown coordinator for
  the splash, set_gui (the core keeps the window's subscription and builds the snapshots)
- tasker drive: one core round (popt_core_task) in every GUI tasker round, and whether the core's end is done
- end: the ports held closed (command port.block_all), the last core rounds for the commands sent at closing
  (at most LAST_ROUNDS rounds and LAST_ROUNDS_S seconds, then on in any case), the sound closed, close_popt in
  its own thread
- no UI client (its making failed): the config save the window declined is requested of the live config here,
  so no setting gets lost (KOORDINATION>GUI-181)

Everything else of the window goes over the client (gui/guiMain/ui_access). tests/test_gui_core_boot holds the
handler names used here to BOOT_NAMES; the S2 ratchet keeps this file at a fixed count, no exception elsewhere.
"""
import threading
import time

from cfg.logger_config import logger

# what this file may use of the core handler - nothing else (tests/test_gui_core_boot)
BOOT_NAMES = frozenset(('get_ui_events', 'get_shutdown_coordinator', 'set_gui', 'popt_core_task', 'get_ph_end',
                        'close_sound_PH', 'close_popt', 'gui_detached'))
LAST_ROUNDS = 10                # closing: core rounds at most for the commands sent last ...
LAST_ROUNDS_S = 1.0             # ... and seconds at most; then the end goes on whatever is still waiting


class CoreBoot:
    """ the live core of the window's process; the window keeps one (PoPT_GUI_Main.core_boot) """

    def __init__(self, popt_handler):
        # the handler's usual name: the S2 ratchet counts every use below (a fixed cap, tests/test_gui_core_boot)
        self._popt_handler = popt_handler

    # ------------------------------------------------------------------ start
    def make_client(self):
        """ the window's UiClient (raises ImportError / AttributeError / TypeError / ValueError without a UI port) """
        from core.ui_port.client import LocalClient
        return LocalClient(self._popt_handler)

    def ui_events(self):
        """ the core's UI event bus for the window's collector; None without one """
        get_events = getattr(self._popt_handler, 'get_ui_events', None)
        return get_events() if callable(get_events) else None

    def shutdown_coordinator(self):
        """ the core's shutdown coordinator for the splash (exit, port reinit); None without one """
        get_coord = getattr(self._popt_handler, 'get_shutdown_coordinator', None)
        return get_coord() if callable(get_coord) else None

    def attach(self, gui):
        """ the window is built: the core keeps its subscription and builds the snapshots (prime) """
        self._popt_handler.set_gui(gui)

    # ------------------------------------------------------------------ tasker drive
    def core_round(self) -> bool:
        """ one round of the core tasker (the core's main loop when PoPT runs with its window); False without one """
        task = getattr(self._popt_handler, 'popt_core_task', None)
        if not callable(task):
            return False
        task()
        return True

    def ended(self) -> bool:
        """ close_popt() is done """
        return bool(self._popt_handler.get_ph_end())

    # ------------------------------------------------------------------ end
    def last_rounds(self, done, drain=None, rounds: int = LAST_ROUNDS, max_s: float = LAST_ROUNDS_S) -> int:
        """ closing, Tk thread: core rounds until done() says the commands sent last are through (drain() hands
            their job_done to the window) or the cap is reached; the rounds run. A failing round ends them: the
            end goes on in any case """
        start = time.monotonic()
        count = 0
        while count < rounds and time.monotonic() - start < max_s and not done():
            count += 1
            try:
                if not self.core_round():
                    break
                if drain is not None:
                    drain()
            except Exception as ex:
                logger.error(f"GUI-Main: closing: last core round failed, going on: {ex!r}", exc_info=True)
                break
        return count

    @staticmethod
    def save_without_client():
        """ the window has no UI client and declined a save_all (quitting): the config save must not get lost """
        from cfg.popt_config import POPT_CFG
        POPT_CFG.request_save()

    def close_sound(self):
        self._popt_handler.close_sound_PH()

    def hand_core_over(self) -> bool:
        """ R81 'close GUI only' (PLAN-HEADLESS>GUI-19): the window goes, the core runs on - the core lets go of
        the window (no callback, no wake into the old Tk) and ticks in its own thread. Tk thread, after the GUI
        tasker ended, BEFORE the Tk root is destroyed; idempotent (PoPT.py calls it again). False: the core has
        no gui_detached (it is not ticked until the window comes back) """
        detach = getattr(self._popt_handler, 'gui_detached', None)
        if not callable(detach):
            return False
        detach()
        return True

    def close_core(self) -> threading.Thread:
        """ close_popt() in its own thread (the window waits for it in its tasker: ended()) """
        thread = threading.Thread(target=self._popt_handler.close_popt, name='close_popt')
        thread.start()
        return thread
