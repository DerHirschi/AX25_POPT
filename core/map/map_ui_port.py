"""
S2 facade of the offline tile sources of the web map (Settings > Web, CONFIG-95 F5).

    map.tile_source     query, admin (mode): state of the source of an offline mode ('folder': data/map_tiles_web,
                        'mbtiles': data/map_tiles_web.mbtiles) - {mode, exists, usable, zoom: [min, max] or None}.
                        Metadata only: no tile, no path, nothing from the folder (core/map/tile_source.source_info
                        reads only the source the user chose, never one the caller names).

admin and local_only like the other settings queries. A mode not in MODES is a user error: JobFailed with a text of
its own (KOORDINATION>GUI-2-127, WEB-160 a: no exception text goes over the net - the remote GUI sees the same text
as the local one; the value sent is never echoed). Tk-free, Python >= 3.8.
"""
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

MODES = ('folder', 'mbtiles')
MODE_TEXT = f"mode: one of {', '.join(MODES)}"


@query('map.tile_source', role='admin', slow=True, local_only=True, args={'mode': str})
def _tile_source(core, mode):
    """ {mode, exists, usable, zoom} of the fixed offline source of mode ('folder' or 'mbtiles') """
    if mode not in MODES:
        raise JobFailed(MODE_TEXT)
    from core.map.tile_source import source_info
    try:
        info = source_info(mode) or {}
    except Exception:           # noqa: BLE001 - a hint only: not usable (as source_info itself)
        info = {}
    zoom = info.get('zoom')
    if not (isinstance(zoom, (tuple, list)) and len(zoom) == 2 and all(isinstance(z, int) for z in zoom)):
        zoom = None
    return {'mode': mode, 'exists': bool(info.get('exists')), 'usable': bool(info.get('usable')),
            'zoom': list(zoom) if zoom else None}
