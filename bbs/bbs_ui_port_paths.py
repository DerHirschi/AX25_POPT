"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), KOORDINATION>BBS-116: the forward path plot
(gui/plots/guiBBS_fwdPath_Plot.py) reads the learned paths without the live database.

    query bbs.fwd_paths   (operator, slow: database)  {own, paths, nodes, more}
        own     the PMS call of the box (pms_cfg 'user'), the start of every path
        paths   [[path, dest_bbs, from_bbs, hops, r1, r2, r3, r4, r5, r6, last], ...] - the rows of fwdPaths, newest
                first, at most PATHS_MAX
        nodes   [[node, address, r1, r2, r3, r4, r5, r6, locator, last], ...] - the rows of fwdNodes, at most NODES_MAX
        more    True if rows were left out
    last is the epoch of lastUpdate (local time, as the DB writes it), None if unreadable; every other field is text
    (hops int). The places of the nodes come from userdb.locations (DEV-UserDB).

Read only, local only. Tk-free.
"""
from bbs.bbs_ui_port_center import epoch_of
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

OFF = 'BBS is off'
NO_DB = 'no database'
PATHS_MAX = 600             # a path row is about 100-350 bytes: well below the 192 KiB of a result
NODES_MAX = 600
FIELD_MAX = 300             # = varchar(300) of fwdPaths.path


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode('latin-1', 'ignore')
    return str(value if value is not None else '')[:FIELD_MAX]


def _row(row, n_text: int) -> list:
    """ the first n_text columns as text, the last one (lastUpdate) as epoch """
    row = list(row or ())
    out = [_text(v) for v in row[:n_text]]
    out += [''] * (n_text - len(out))
    out.append(epoch_of(row[n_text], utc=False) if len(row) > n_text else None)
    return out


def _db(core):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        raise JobFailed(OFF)
    db = bbs.get_db()
    if db is None:
        raise JobFailed(NO_DB)
    return bbs, db


@query('bbs.fwd_paths', role='operator', local_only=True, slow=True)
def _fwd_paths(core):
    """ the learned forward paths and nodes of the box for the path plot: {own, paths, nodes, more} """
    bbs, db = _db(core)
    cfg = bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}
    own = _text((cfg or {}).get('user', '') if isinstance(cfg, dict) else '')
    paths = []
    for row in db.bbs_get_fwdPaths() or ():
        path = _row(row, 10)
        try:
            path[3] = int(path[3] or 0)          # hops
        except ValueError:
            path[3] = 0
        paths.append(path)
    paths.sort(key=lambda p: -(p[10] or 0))
    nodes = [_row(row, 9) for row in (db.fwd_node_get() or ())]
    more = len(paths) > PATHS_MAX or len(nodes) > NODES_MAX
    return {'own': own, 'paths': paths[:PATHS_MAX], 'nodes': nodes[:NODES_MAX], 'more': more}
