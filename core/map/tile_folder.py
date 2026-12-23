"""
Map tiles from a folder the sysop fills himself (PRIO 66, mode 'folder' of web.bbs.map_tiles).

Layout: the usual tile scheme <root>/<z>/<x>/<y>.png (or .jpg/.jpeg), e.g. data/map_tiles_web/12/2148/1388.png.
Where the tiles come from is the sysop's decision; PoPT never downloads into this folder. Their source/licence
text goes into <root>/ATTRIBUTION.txt and is shown under the map (text only, first line, cut).

Read only, never a request to any host. The path is built from checked integers only; a file that is a link out
of the folder, too big or not a regular file counts as missing. stdlib only (Python >= 3.8), no Tk.
"""
import os
import re

from cfg.constant import CFG_data_path

FOLDER_NAME = 'map_tiles_web'
ATTRIBUTION_FILE = 'ATTRIBUTION.txt'
ATTRIBUTION_MAX = 160           # characters shown
EXTENSIONS = ('png', 'jpg', 'jpeg')
ZOOM_MAX = 30                   # beyond any tile scheme; a bigger folder name is ignored
_CTRL = re.compile(r'[\x00-\x1f\x7f]+')
_ZOOM_DIR = re.compile(r'\A[0-9]{1,2}\Z')


def default_root() -> str:
    return os.path.join(CFG_data_path, FOLDER_NAME)


class TileFolder:
    def __init__(self, root: str = '', max_bytes: int = 512 * 1024):
        self.root = os.path.realpath(root or default_root())
        self.max_bytes = int(max_bytes)

    def get(self, z: int, x: int, y: int):
        """ Tile bytes or None. z/x/y must be non-negative integers (the caller checked the range). """
        if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (z, x, y)):
            return None
        for ext in EXTENSIONS:
            path = os.path.join(self.root, str(z), str(x), f'{y}.{ext}')
            data = self._read(path)
            if data is not None:
                return data
        return None

    def _read(self, path: str):
        try:
            real = os.path.realpath(path)
            if os.path.commonpath([real, self.root]) != self.root:
                return None                             # a link out of the folder
            st = os.stat(real)
        except (OSError, ValueError):
            return None                                 # not there (the usual case) or not usable
        if not os.path.isfile(real) or st.st_size <= 0 or st.st_size > self.max_bytes:
            return None
        try:
            with open(real, 'rb') as f:
                return f.read(self.max_bytes + 1)[:self.max_bytes]
        except OSError:
            return None                                 # vanished or unreadable meanwhile: missing

    def attribution(self) -> str:
        """ First line of ATTRIBUTION.txt, control characters removed, at most ATTRIBUTION_MAX; '' if none. """
        try:
            with open(os.path.join(self.root, ATTRIBUTION_FILE), 'rb') as f:
                raw = f.read(4 * ATTRIBUTION_MAX)
        except OSError:
            return ''                                   # no file: the page shows no source line
        text = raw.decode('utf-8', errors='replace').lstrip('﻿')
        line = next((ln for ln in text.splitlines() if ln.strip()), '')
        return _CTRL.sub(' ', line).strip()[:ATTRIBUTION_MAX]

    def zoom_range(self):
        """ (min, max) of the zoom folders <root>/<z> (plain numbers 0..ZOOM_MAX), None if there is none (O3). """
        try:
            names = os.listdir(self.root)
        except OSError:
            return None
        zooms = [int(n) for n in names if _ZOOM_DIR.match(n) and int(n) <= ZOOM_MAX
                 and os.path.isdir(os.path.join(self.root, n))]
        return (min(zooms), max(zooms)) if zooms else None

    def exists(self) -> bool:
        return os.path.isdir(self.root)
