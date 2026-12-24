"""
R53 (one-file exe): read-only files that come with PoPT - help texts (data/help), images (data/image), the
logo (popt.png, gui/popt_logo_128.png) and the window icon (favicon.ico).

PoPT works in its own folder (core/frozen_workdir.enter_exe_folder) and read these files relative to it. In a
PyInstaller one-file exe they are not there: the bundle unpacks to sys._MEIPASS, a temporary folder. Help,
images, logo and icon were missing ("Window icon: no logo file", "No such file or directory: ...popt.png").

bundled() / bundled_dir() look in this order and take the first that exists:
    1. the working folder (the folder of the exe or of PoPT.py): a sysop's own file wins, and a script start
       (or a one-folder exe) keeps the relative path it always had
    2. sys._MEIPASS (PyInstaller bundle)
    3. the source folder (parent of cfg/), for a start from another working folder
Nothing exists: the working-folder path - the caller's error handling stays as it was.

User data under data/ (config, BBS, logs, userdata/help) is never resolved here: it stays in the working folder.
Standard library only: imported by cfg.constant before the logger.
"""
import os
import sys

SOURCE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bases() -> list:
    out = []
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        out.append(str(meipass))
    out.append(SOURCE_DIR)
    return out


def _resolve(rel: str, exists) -> str:
    rel = str(rel)
    if os.path.isabs(rel) or exists(rel):
        return rel
    for base in _bases():
        cand = os.path.join(base, rel)
        if exists(cand):
            return cand
    return rel


def bundled(rel: str) -> str:
    """ path of a shipped file (relative to the PoPT folder, e.g. 'popt.png', 'data/image/gui_png/x.png') """
    return _resolve(rel, os.path.isfile)


def bundled_dir(rel: str) -> str:
    """ path of a shipped folder (e.g. 'data/help', 'data/image/APRS_icons'); keeps a trailing separator """
    rel = str(rel)
    tail = rel[-1] if rel and rel[-1] in ('/', os.sep) else ''
    path = _resolve(rel.rstrip('/' + os.sep) or rel, os.path.isdir)
    return path + tail if tail and not path.endswith(tail) else path
