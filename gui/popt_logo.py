"""PoPT logo for the GUI (PRIO 33): start splash and window icons.

popt.png in the repository root is 1024x1024 (2.4 MB): decoding it takes 60-180 ms here and much longer on a
Raspberry Pi. So the GUI reads the small copy gui/popt_logo_128.png (made from popt.png) and falls back to
popt.png only when the copy is missing. Pillow scales smoothly when it is there, else tk.PhotoImage.subsample
(whole steps). One image per size and Tk root (cached on the root, gone with it); None when nothing can be
loaded - callers then show no logo. Never raises.
"""
import math
import os
import tkinter as tk

from cfg.bundled import bundled
from cfg.logger_config import logger

# relative to the PoPT folder; read through cfg.bundled.bundled (R53: one-file exe has them in sys._MEIPASS)
LOGO_SMALL = os.path.join('gui', 'popt_logo_128.png')
LOGO_FULL = 'popt.png'
SMALL_SIZE = 128
ICON_SIZE = 64
SPLASH_SIZE = 96
_CACHE_ATTR = '_popt_logo_cache'


def logo_file(size: int) -> str:
    """ the small copy up to its size, popt.png above it or when the copy is missing """
    small = bundled(LOGO_SMALL)
    if size <= SMALL_SIZE and os.path.isfile(small):
        return small
    return bundled(LOGO_FULL)


def subsample_step(width: int, size: int) -> int:
    """ whole step for tk.PhotoImage.subsample: the result is at most size pixels wide """
    return max(1, math.ceil(width / max(1, size)))


def _load(master, size: int):
    path = logo_file(size)
    if not os.path.isfile(path):
        return None
    try:
        from PIL import Image, ImageTk
    except ImportError:
        Image = None
    if Image is not None:
        with Image.open(path) as img:
            img = img.convert('RGBA')
            img.thumbnail((size, size), Image.LANCZOS)
            return ImageTk.PhotoImage(img, master=master)
    full = tk.PhotoImage(file=path, master=master)
    step = subsample_step(full.width(), size)
    return full.subsample(step) if step > 1 else full


def logo_image(master, size: int = SPLASH_SIZE):
    """ PhotoImage of the logo, at most size x size pixels, or None """
    try:
        root = master._root()
        cache = root.__dict__.setdefault(_CACHE_ATTR, {})
        if size not in cache:
            cache[size] = _load(root, size)
        return cache[size]
    except Exception as ex:
        logger.debug(f"PoPT logo: {ex!r}")
        return None
