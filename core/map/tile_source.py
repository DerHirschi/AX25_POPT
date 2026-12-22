"""
State of the offline tile sources of the web map (PRIO 66 O2): is the folder data/map_tiles_web or the file
data/map_tiles_web.mbtiles there, readable, and which zoom levels does it have. For the hint in Settings > Web.

Only local reads, never a request to any host; any error -> 'not usable'. stdlib only, no Tk.
"""
from core.map.tile_folder import TileFolder, default_root
from core.map.tile_mbtiles import TileMBTiles, default_path

OFFLINE_MODES = ('folder', 'mbtiles')


def source_info(mode: str, root: str = '', path: str = '') -> dict:
    """ {'mode', 'where', 'exists', 'usable', 'zoom': (min, max) or None}; None if mode is no offline mode.
    root/path: for tests only (default: data/map_tiles_web, data/map_tiles_web.mbtiles). """
    if mode not in OFFLINE_MODES:
        return None
    if mode == 'folder':
        where = root or default_root()
        info = {'mode': mode, 'where': where, 'exists': False, 'usable': False, 'zoom': None}
        try:
            src = TileFolder(where)
            info['exists'] = src.exists()
            info['zoom'] = src.zoom_range() if info['exists'] else None
            info['usable'] = info['zoom'] is not None
        except Exception:       # noqa: BLE001 - a hint only: not usable
            info['usable'] = False
        return info
    where = path or default_path()
    info = {'mode': mode, 'where': where, 'exists': False, 'usable': False, 'zoom': None}
    src = None
    try:
        src = TileMBTiles(where)
        info['exists'] = src.exists()
        if info['exists'] and src.readable():
            info['usable'] = True
            info['zoom'] = src.zoom_range()
    except Exception:           # noqa: BLE001 - a hint only: not usable
        info['usable'] = False
    finally:
        if src is not None:
            src.close()
    return info
