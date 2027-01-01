"""
Running the core without GUI (server, 24/7).

- ShutdownRequest: installs the stop signals. First signal = clean shutdown
  (save data, close ports). Second signal = immediate exit. Used with GUI as
  well (tag 'GUI'): the GUI tasker sees the request and closes PoPT like
  'close window', without a question (systemctl stop, reboot, logoff).
  Linux/macOS: SIGINT, SIGTERM, SIGHUP. Windows: SIGINT (Ctrl+C), SIGBREAK
  (Ctrl+Break) and, over SetConsoleCtrlHandler, closing the console window,
  logoff and shutdown.
- run_core(): waits in the main thread until a stop is requested or the core
  stops itself, then closes the core.

No Tk dependency, stdlib only (Python >= 3.8).
"""
import os
import signal
import threading
import time

from cfg.logger_config import logger
from fnc.os_fnc import is_windows

# Windows console control events (wincon.h)
_CTRL_CLOSE_EVENT    = 2
_CTRL_LOGOFF_EVENT   = 5
_CTRL_SHUTDOWN_EVENT = 6
# Windows gives the process about 5 s after a close/logoff/shutdown event
_WIN_CTRL_WAIT       = 4.5


class ShutdownRequest:
    def __init__(self, exit_fnc=None, tag='Headless'):
        self.tag         = tag                 # log prefix: 'Headless' or 'GUI'
        self.event       = threading.Event()   # stop requested
        self.done        = threading.Event()   # shutdown finished
        self.count       = 0
        self.reason      = ''
        self._exit_fnc   = exit_fnc or (lambda code: os._exit(code))
        self._win_handler = None               # keep a reference (ctypes callback)

    # ====================================
    def request(self, reason: str):
        """ Called by a signal or by code. Second call = immediate exit """
        self.count += 1
        if self.count == 1:
            self.reason = reason
            logger.info(f"{self.tag}: stop requested ({reason}), closing PoPT ...")
            self.event.set()
            return
        logger.warning(f"{self.tag}: second stop request ({reason}), exiting immediately")
        self._exit_fnc(1)

    def is_set(self):
        return self.event.is_set()

    # ====================================
    def install(self):
        """ Must be called from the main thread """
        self.install_signals()
        if is_windows():
            self._install_win_ctrl_handler()

    def install_signals(self):
        """ the signal handlers only (main thread). R83 Mac-C (KOORDINATION, crash class B): Tk 9 on aqua sets its
        own SIGINT/SIGTERM handler when a Tk root is made (TkMacOSXSignalHandler -> Tcl_Exit, the Destroy bindings
        then run without the GIL: abort, nothing saved). Whoever makes a Tk root after install() calls this again
        right after it, so the signal stays PoPT's: closed like 'close window', data saved """
        names = ['SIGINT', 'SIGTERM']
        if is_windows():
            names.append('SIGBREAK')
        else:
            names.append('SIGHUP')
        for name in names:
            signum = getattr(signal, name, None)
            if signum is None:
                continue
            try:
                signal.signal(signum, self._on_signal)
            except (ValueError, OSError) as ex:
                logger.warning(f"Headless: can't install {name}: {ex}")

    def _on_signal(self, signum, _frame):
        try:
            name = signal.Signals(signum).name
        except (ValueError, AttributeError):
            name = str(signum)
        self.request(name)

    def _install_win_ctrl_handler(self):
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return
        handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

        def _handler(ctrl_type):
            if ctrl_type not in (_CTRL_CLOSE_EVENT, _CTRL_LOGOFF_EVENT, _CTRL_SHUTDOWN_EVENT):
                return False    # Ctrl+C / Ctrl+Break: Python's own handler -> signals
            if not self.event.is_set():
                self.request(f"console event {ctrl_type}")
            # Windows ends the process when the handler returns: give the shutdown its time
            self.done.wait(_WIN_CTRL_WAIT)
            return True

        self._win_handler = handler_type(_handler)
        try:
            if not ctypes.windll.kernel32.SetConsoleCtrlHandler(self._win_handler, True):
                logger.warning("Headless: SetConsoleCtrlHandler failed")
        except (AttributeError, OSError) as ex:
            logger.warning(f"Headless: SetConsoleCtrlHandler: {ex}")


def run_core(popt_core, shutdown: ShutdownRequest, poll=0.5, heartbeat=None, prompt=None, gui_request=None):
    """
    Blocks until a stop is requested or the core stops, then closes the core.
    heartbeat: core.headless_status.Heartbeat (sign of life in the log) or None
    prompt: core.console_prompt.ConsolePrompt (PRIO 138, terminal only) or None
    gui_request: threading.Event (R81 "close GUI only"): set by [G] of the prompt -> returns 'gui' at once and
    leaves the core running (the caller builds the GUI again); otherwise None after the core is closed
    """
    t_start = time.monotonic()
    if prompt is not None:
        prompt.start()
    try:
        while not shutdown.is_set() and popt_core.is_running:
            if gui_request is not None and gui_request.is_set():
                if prompt is not None:
                    prompt.stop()
                logger.info(f"Headless: GUI start requested after {round(time.monotonic() - t_start)} s, "
                            f"the core keeps running")
                return 'gui'
            # short timeout: on Windows the main thread only sees Ctrl+C between waits
            shutdown.event.wait(poll)
            if heartbeat is not None:
                heartbeat.tick(popt_core)
    except KeyboardInterrupt:
        shutdown.request('KeyboardInterrupt')
    if prompt is not None:
        prompt.stop()
    logger.info(f"Headless: ran {round(time.monotonic() - t_start)} s")
    try:
        popt_core.close_popt()
    finally:
        shutdown.done.set()
    return None
