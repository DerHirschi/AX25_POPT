"""
Path checks shared by the modules that keep files in a folder of their own (SECURITY>CORE-11).
inside(root, path): path - after resolving symlinks - lies in root. Tk-free, Python >= 3.8.
"""
import os
import re

_SEP_RE = re.compile(r'[\\/]')


def bad_parts(path) -> bool:
    """ empty, NUL or a '..' component """
    text = str(path or '')
    return not text or '\0' in text or '..' in _SEP_RE.split(text)


def inside(root, path) -> bool:
    """ realpath(path) is root or below it (realpath(root)); empty/NUL/'..' paths and roots are refused,
    a symlink that leads out is out """
    if bad_parts(root) or bad_parts(path):
        return False
    try:
        real_root = os.path.realpath(str(root))
        real_path = os.path.realpath(str(path))
        return os.path.commonpath([real_root, real_path]) == real_root
    except (ValueError, OSError):           # other drive (Windows), unreadable
        return False
