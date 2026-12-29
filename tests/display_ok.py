"""Whether Tk tests can open a window (KOORDINATION>TESTWACHE-157, R81 Mac fit run).

    from tests.display_ok import display_ok
    @unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')

Linux and the other X11 systems: DISPLAY or WAYLAND_DISPLAY must be set (xvfb-run sets DISPLAY). macOS (aqua) and
Windows have no such variable - there Tk always has the real screen. Then one Tk try: a TclError (no X server
behind DISPLAY, no window server) means no display. The answer is kept for the process; the try window is
withdrawn and destroyed at once and leaves no default root behind.
"""
import os
import sys

_CACHE = {}


def has_display_env(environ=None, platform=None) -> bool:
    """ the environment says a window can be opened (no Tk try) """
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    if platform == 'darwin' or platform.startswith('win') or platform == 'cygwin':
        return True
    return bool(environ.get('DISPLAY') or environ.get('WAYLAND_DISPLAY'))


def _tk_try() -> bool:
    try:
        import tkinter
    except ImportError:
        return False
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        return False
    try:
        root.withdraw()
    finally:
        root.destroy()
    return True


def display_ok() -> bool:
    """ True when a Tk window can be opened here (cached per process) """
    if 'ok' not in _CACHE:
        _CACHE['ok'] = has_display_env() and _tk_try()
    return _CACHE['ok']
