"""
TNC2 emulator: constants and pure helpers the port settings need, without the emulator's classes (R60). transport
and commands keep every name (the same objects); config, setup and gui/settings/port_settings/tnc2emu_model take
them from here. Nothing at import but stdlib (os, sys).
"""
import os
import sys

LOCAL_BINDS = ('127.0.0.1', '::1')      # no 'localhost': /etc/hosts may point it elsewhere (review R20a)
TCP_DEFAULT_PORT = 10093
# TF parameters after reset (own values of the emulator; the TF command table lives in commands)
TF_DEFAULTS = {
    'A': 1, 'E': 1, 'F': 500, 'K': 0, 'M': '', 'N': 10, 'O': 2, 'P': 32, 'R': 1, 'T': 25, 'U': 0,
    'W': 10, 'X': 1, 'Z': 3, '@D': 0, '@F': 0, '@I': 60, '@T2': 150, '@T3': 18000, '@U': 0, '@V': 0,
}


def norm_bind(text) -> str:
    """ Bind address as stored: empty -> 127.0.0.1, 'localhost' -> 127.0.0.1 (never resolved). """
    text = str(text or '').strip()
    if not text or text.lower() == 'localhost':
        return '127.0.0.1'
    return text


def parse_ser_format(fmt: str):
    """ '8N1' -> (8, 'N', 1). Raises ValueError. """
    fmt = str(fmt or '8N1').upper().strip()
    if not 3 <= len(fmt) <= 5 or fmt[0] not in '5678' or fmt[1] not in 'NEOMS':
        raise ValueError(f'serial format {fmt!r}')
    stop = fmt[2:]
    if stop not in ('1', '2', '15', '1.5'):
        raise ValueError(f'serial format {fmt!r}')
    return int(fmt[0]), fmt[1], 1.5 if stop in ('15', '1.5') else int(stop)


def pty_available() -> bool:
    """ P14 (platform audit r42 part 3): a pseudo terminal needs os.openpty and termios (tty.setraw); Windows has
        neither. The port settings offer the transport 'pty' only where this is True. """
    if not hasattr(os, 'openpty') or sys.platform == 'win32':
        return False
    try:
        import termios  # noqa: F401
        import fcntl  # noqa: F401
    except ImportError:
        return False
    return True
