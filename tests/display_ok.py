"""Whether Tk tests can open a window (KOORDINATION>TESTWACHE-157, R81 Mac fit run).

    from tests.display_ok import display_ok
    @unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')

Linux and the other X11 systems: DISPLAY or WAYLAND_DISPLAY must be set (xvfb-run sets DISPLAY). macOS (aqua) and
Windows have no such variable - there Tk always has the real screen. Then one Tk try: a TclError (no X server
behind DISPLAY, no window server) means no display. The answer is kept for the process; the try window is
withdrawn and destroyed at once and leaves no default root behind.

DISPLAY set but no window (KOORDINATION, R81: a crashed xvfb must not look like a green run): one WARNING line on
stderr per process, and with POPT_FUNK_REQUIRE_DISPLAY=1 (pi_suite sets it on the test hosts) an error instead of
a skip - DisplayMissing at import or in setUp makes the module red.
"""
import os
import sys

_CACHE = {}
REQUIRE = 'POPT_FUNK_REQUIRE_DISPLAY'


class DisplayMissing(RuntimeError):
    """ the environment names a display, Tk cannot open a window there, and POPT_FUNK_REQUIRE_DISPLAY=1 """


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


def _named_display(environ) -> str:
    return ' '.join(f'{k}={environ[k]!r}' for k in ('DISPLAY', 'WAYLAND_DISPLAY') if environ.get(k)) or sys.platform


def display_ok(environ=None) -> bool:
    """ True when a Tk window can be opened here (cached per process); see the module text for a display the
    environment names but Tk cannot open """
    environ = os.environ if environ is None else environ
    if 'ok' not in _CACHE:
        env = has_display_env(environ)
        _CACHE['ok'] = env and _tk_try()
        _CACHE['broken'] = env and not _CACHE['ok']
        if _CACHE['broken']:
            sys.stderr.write(f'WARNING [display_ok] {_named_display(environ)} set, but Tk cannot open a window '
                             f'- the Tk tests are skipped\n')
    if _CACHE.get('broken') and environ.get(REQUIRE, '').strip() == '1':
        raise DisplayMissing(f'{_named_display(environ)} set, but Tk cannot open a window ({REQUIRE}=1)')
    return _CACHE['ok']
