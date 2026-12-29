"""
PRIO 138 (B7): the console prompt of a core that runs without GUI in a terminal.

    PoPT runs without GUI.  [B] quit   [G] start GUI   [S] status

- Only with a real terminal (stdin and stdout are TTYs) and without --no-prompt (scripts, services).
- [B] asks once (y/n), then requests the normal shutdown (data saved, ports closed). Ctrl+C works as before.
- [S] prints the status line of the heartbeat (core/headless_status.status_line).
- [G] is shown and accepted only when the host has a desktop (has_desktop) AND a GUI start is given
  (gui_start; the local GUI over localhost is B8). Otherwise it is hidden and refused.
- While the prompt runs, the console log handlers show WARNING and above only (the log files keep everything,
  tracebacks go there through the hooks of cfg/logger_config.py); the prompt is shown again after an answer.
- Reads in its own daemon thread: the main thread stays in run_core() and keeps seeing signals.

stdlib only, Python >= 3.8, no Tk.
"""
import logging
import os
import sys
import threading

from cfg.logger_config import logger

PROMPT_LINE   = "{head}  [B] quit   {gui}[S] status  > "
HEAD_NOGUI    = "PoPT runs without GUI."
HEAD_GUI_OFF  = "GUI closed, PoPT core runs."       # R81: after "close GUI only"
GUI_ITEM      = "[G] start GUI   "
YES           = ('y', 'yes', 'j', 'ja')


def has_desktop(env=None, platform=None) -> bool:
    """ True when a GUI window could open on this host. Linux/BSD: DISPLAY or WAYLAND_DISPLAY set. macOS: not
        over SSH (no Aqua session). Windows: not as a service (session 0) and not over SSH. """
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    if platform.startswith('win'):
        if env.get('SSH_CONNECTION') or env.get('SSH_CLIENT'):
            return False
        return env.get('SESSIONNAME', 'Console').lower() != 'services' and _win_session_id() != 0
    if platform == 'darwin':
        return not (env.get('SSH_CONNECTION') or env.get('SSH_CLIENT') or env.get('SSH_TTY'))
    return bool(env.get('DISPLAY') or env.get('WAYLAND_DISPLAY'))


def _win_session_id():
    """ the Windows session id of this process (0 = services); None when it cannot be read """
    try:
        import ctypes
        sid = ctypes.c_ulong()
        if ctypes.windll.kernel32.ProcessIdToSessionId(ctypes.windll.kernel32.GetCurrentProcessId(),
                                                        ctypes.byref(sid)):
            return sid.value
    except (ImportError, AttributeError, OSError):      # not on Windows / no kernel32: treat as unknown
        pass
    return None


def prompt_allowed(no_prompt: bool, stdin=None, stdout=None) -> bool:
    """ the prompt runs only in a real terminal and without --no-prompt """
    if no_prompt:
        return False
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    try:
        return bool(stdin is not None and stdout is not None and stdin.isatty() and stdout.isatty())
    except (AttributeError, ValueError, OSError):        # closed or odd stream: no prompt
        return False


def _console_handlers(loggers):
    """ the stream handlers to the terminal (not the log files) of the given loggers """
    out = []
    for lg in loggers:
        for h in getattr(lg, 'handlers', ()):
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
                out.append(h)
    return out


class ConsolePrompt:
    """ start() after the core runs, stop() when run_core() ends """

    def __init__(self, shutdown, status=None, gui_start=None, desktop=None, inp=None, out=None, loggers=None,
                 head=HEAD_NOGUI):
        self._shutdown  = shutdown              # core.headless.ShutdownRequest
        self._status    = status                # () -> str
        self._gui_start = gui_start             # () -> None, starts the local GUI (B8); None = no [G]
        self._desktop   = has_desktop() if desktop is None else bool(desktop)
        self._inp       = inp or input
        self._out       = out or (lambda text: print(text, flush=True))
        self._loggers   = loggers
        self._levels    = []                    # (handler, old level) to give back in stop()
        self._thread    = None
        self._stopped   = threading.Event()
        self._head      = head

    @property
    def gui_offered(self) -> bool:
        return self._desktop and callable(self._gui_start)

    def prompt_text(self) -> str:
        return PROMPT_LINE.format(head=self._head, gui=GUI_ITEM if self.gui_offered else '')

    # ------------------------------------------------------------------ run
    def start(self):
        if self._loggers is None:
            from cfg.logger_config import LOG_BOOK
            self._loggers = (logger, LOG_BOOK)
        for h in _console_handlers(self._loggers):
            self._levels.append((h, h.level))
            if h.level < logging.WARNING:
                h.setLevel(logging.WARNING)
        logger.info(f"Headless: console prompt on (GUI start {'offered' if self.gui_offered else 'hidden'})")
        self._thread = threading.Thread(target=self._loop, name='console_prompt', daemon=True)
        self._thread.start()

    def stop(self):
        self._stopped.set()
        for h, level in self._levels:
            h.setLevel(level)
        self._levels = []

    def _read(self, text):
        try:
            return self._inp(text)
        except (EOFError, OSError, ValueError, KeyboardInterrupt):
            # stdin closed or the terminal went away: the prompt ends, the core goes on (Ctrl+C is a signal)
            return None

    def _loop(self):
        while not self._stopped.is_set() and not self._shutdown.is_set():
            answer = self._read(self.prompt_text())
            if answer is None:
                logger.info("Headless: console prompt ended (no input)")
                return
            if self._stopped.is_set() or self._shutdown.is_set():
                return
            self.handle(answer)
            if self._stopped.is_set():
                return

    def handle(self, answer: str):
        """ one answer of the prompt (also used by the tests) """
        key = (answer or '').strip().lower()[:1]
        if key in ('b', 'q'):
            sure = self._read("Stations will be stopped. Sure? [y/n] ")
            if sure is not None and sure.strip().lower() in YES:
                self._shutdown.request('console prompt')
            else:
                self._out("Not stopped.")
        elif key == 's':
            try:
                self._out(self._status() if self._status else "no status")
            except Exception as ex:      # noqa: a broken status must not end the prompt
                logger.warning(f"Headless: console status failed: {ex!r}", exc_info=True)
                self._out("status not available, see the log")
        elif key == 'g':
            if not self.gui_offered:
                self._out("No GUI start here (no desktop on this host, or no local GUI available).")
                return
            try:
                self._gui_start()
                self._out("GUI is starting ...")
                self._stopped.set()     # R81: the GUI takes over; this reader ends (no second stdin reader later)
            except Exception as ex:      # noqa: the GUI start must not end the core
                logger.error(f"Headless: GUI start failed: {ex!r}", exc_info=True)
                self._out("GUI start failed, see the log")
        elif key:
            self._out("Unknown answer.")
