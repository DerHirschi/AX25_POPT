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

    query bbs.fwd_net     (operator, slow: database)  PRIO 101 (c), spec bbs_forward.md 3.20
    query bbs.route_why_box (operator, slow)          R71 PRIO 101 (c), spec bbs_forward.md 3.8a: the route of a PN
        to a box and why (BBS.route_why_box)
        args days (1..90, default 30), partner ('' = all, else one BBS call)
        {own, days, more, nodes, edges, origins, partners} of the 58c network data (bbs/bbs_fwd_net.py)

Read only, local only. Tk-free.
"""
from bbs import bbs_fwd_net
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


@query('bbs.fwd_net', role='operator', local_only=True, slow=True,
       args={'days': (int, bbs_fwd_net.DAYS_DEFAULT), 'partner': (str, '')})
def _fwd_net(core, days=bbs_fwd_net.DAYS_DEFAULT, partner=''):
    """ the forward network of the box over 'days' (PRIO 101 c): {own, days, more, nodes, edges, origins,
        partners}; days 1..90, partner '' or one BBS call (letters, digits, at most 9) """
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= bbs_fwd_net.DAYS_MAX:
        raise ValueError(f'days: a number 1..{bbs_fwd_net.DAYS_MAX}')
    if not isinstance(partner, str) or len(partner) > bbs_fwd_net.CALL_MAX or \
            (partner and not (partner.isascii() and partner.isalnum())):
        raise ValueError(f'partner: a BBS call, at most {bbs_fwd_net.CALL_MAX} letters or digits')
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        raise JobFailed(OFF)
    get = getattr(bbs, 'get_fwd_net', None)
    if not callable(get):
        raise JobFailed(NO_DB)
    return get(days, partner.upper())


ADDRESS_MAX = 40        # bbs_submit ADDRESS_RE: an H address of at most 40 characters


@query('bbs.route_why_box', role='operator', local_only=True, slow=True, args={'address': str})
def _route_why_box(core, address):
    """ R71 (PRIO 101 c): which partner a PN to the box at 'address' (BBS call or H address) would take and why
        (BBS.route_why_box): {at, box, kind, partner, reason, steps, alternatives, blocked}; read only """
    if not isinstance(address, str) or not address.strip() or len(address) > ADDRESS_MAX \
            or not all(c.isascii() and (c.isalnum() or c in '.#-') for c in address.strip()):
        raise ValueError(f'address: a BBS call or an H address, at most {ADDRESS_MAX} characters')
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        raise JobFailed(OFF)
    get = getattr(bbs, 'route_why_box', None)
    if not callable(get):
        raise JobFailed('not available')
    return get(address.strip().upper())
