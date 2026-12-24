"""R53 (user find, KOORDINATION): libXft before 2.3.5 cannot draw the glyphs of colour fonts (Noto Color Emoji and
the like): X ends the whole process with 'BadLength ... RenderAddGlyphs' as soon as Tk falls back to such a font for
one character (an icon in the main window, an emoji in a received text or mail). Python cannot catch that.

Before the first Tk window of the process (fontconfig reads its configuration once, at the first font), apply()
checks the libXft Tk really uses (/proc/self/maps after 'import tkinter', XftGetVersion via ctypes; no new
dependency). Older than 2.3.5: fontconfig gets a configuration that includes the usual one and rejects colour fonts,
so Tk falls back to plain fonts (a box or a plain glyph instead of a crash) - for every character, also the ones of
other stations. Logged once at INFO. Linux only; elsewhere and with a fixed libXft nothing changes.

Tk-free except 'import tkinter' (to load the library Tk links); never raises."""
import ctypes
import os
import sys
import tempfile

from cfg.logger_config import logger

XFT_FIXED = 20305               # libXft 2.3.5: colour glyphs work (XftGetVersion: major*10000 + minor*100 + rev)
BASE_CONF = '/etc/fonts/fonts.conf'
# colour fonts: fontconfig >= 2.11.91 knows the property 'color'; the families for an older fontconfig
COLOR_FAMILIES = ('Noto Color Emoji', 'Apple Color Emoji', 'Segoe UI Emoji', 'Twemoji', 'Twitter Color Emoji',
                  'JoyPixels', 'EmojiOne Color', 'Emoji One', 'OpenMoji Color', 'Blobmoji')

_state = {'done': False, 'result': None}


def version_text(version) -> str:
    if not version:
        return 'unknown'
    return f'{version // 10000}.{version // 100 % 100}.{version % 100}'


def loaded_xft(maps_path='/proc/self/maps'):
    """ path of the libXft mapped into this process (Tk linked with Xft), None without """
    try:
        with open(maps_path, encoding='utf-8', errors='replace') as maps:
            for line in maps:
                path = line.split()[-1] if line.strip() else ''
                if os.path.basename(path).startswith('libXft.so'):
                    return path
    except OSError:
        return None
    return None


def xft_version(path):
    """ XftGetVersion() of that library, 0 if it cannot be asked """
    if not path:
        return 0
    try:
        return int(ctypes.CDLL(path).XftGetVersion())
    except (OSError, AttributeError, ValueError, TypeError):
        return 0


def conf_text(base: str) -> str:
    """ a fontconfig configuration: the usual one, colour fonts rejected """
    families = ''.join(f'<pattern><patelt name="family"><string>{name}</string></patelt></pattern>'
                       for name in COLOR_FAMILIES)
    return ('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
            f'  <include ignore_missing="yes">{base}</include>\n'
            '  <selectfont><rejectfont>\n'
            '    <pattern><patelt name="color"><bool>true</bool></patelt></pattern>\n'
            f'    {families}\n'
            '  </rejectfont></selectfont>\n</fontconfig>\n')


def write_conf(base: str) -> str:
    """ the configuration in a private file (kept while PoPT runs: fontconfig may read it again) """
    fd, path = tempfile.mkstemp(prefix='popt_fontconfig_', suffix='.conf')
    with os.fdopen(fd, 'w', encoding='utf-8') as conf:
        conf.write(conf_text(base))
    return path


def needs_guard(version) -> bool:
    """ only a known old libXft (0: not asked - Tk without Xft or no answer: nothing to do) """
    return 0 < version < XFT_FIXED


def apply(environ=None, maps_path='/proc/self/maps', platform=None):
    """ once per process, before the first Tk window. Returns ('off'|'fixed'|'guarded'|'no_xft'|'error', version) """
    if _state['done']:
        return _state['result']
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    result = ('off', 0)
    try:
        if platform.startswith('linux'):
            import tkinter  # noqa: F401  (loads _tkinter, libtk and the libXft it links)
            path = loaded_xft(maps_path)
            version = xft_version(path)
            if not path:
                result = ('no_xft', 0)
            elif not needs_guard(version):
                result = ('fixed', version)
                logger.info(f"GUI: libXft {version_text(version)}, colour emoji fonts allowed")
            else:
                base = environ.get('FONTCONFIG_FILE') or BASE_CONF
                environ['FONTCONFIG_FILE'] = write_conf(base)
                result = ('guarded', version)
                logger.info(f"GUI: libXft {version_text(version)} < 2.3.5 cannot draw colour emoji (X error "
                            f"BadLength): colour fonts switched off for this run, symbols in plain fonts")
    except Exception as ex:     # never stop the start: without the guard it is the old behaviour
        result = ('error', 0)
        logger.warning(f"GUI: libXft check failed ({ex!r}), colour fonts unchanged")
    _state['done'] = True
    _state['result'] = result
    return result
