# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
Text output of the routing tables in TheNetNode format (TNN manual (N)ODES, (R)OUTES, (L)INKS,
(P)ARMS, (MH)EARD; layout checked against own TNN console captures) for the node CLI.

All functions read the routing database of the engine under its lock and
return a str with '\r' line ends. No function changes any routing state.

TNN-CB display variants followed (names as TNN calls them): SHOW_DESTNODES, NONODESFIX,
CONNECTTIME, ROUTESMOD_L3RTTSHOW, ROUTESMODVIANODES, LINKSMODINFO,
LINKSMODSYNTAXFIX, PROXYFUNC (no proxy links in PoPT: column stays blank).
"""
from __future__ import annotations
import fnmatch
import time

from ax25.ax25_netrom.codec import norm_call, split_call
from cfg.logger_config import logger
from cfg.units import distance_unit, fmt_distance, to_display_distance
from core.routing.lock_log import fmt_line
from core.routing.routing_db import CLI_WAIT, read_lock
from core.routing.constants import (
    DG, VC, VC_FAR, DIRTY, INP, TNN, THENET, NETROM, FLEXNET, LOCAL, MEASURED_LOCAL, TYPE_CODES,
)

OPT_ALIAS = 0x100
OPT_SSID_RANGE = 0x200
NODES_OPTIONS = OPT_ALIAS | VC | DG              # SHOW_DESTNODES: ccpnod()
DEST_OPTIONS = OPT_SSID_RANGE | VC | VC_FAR      # SHOW_DESTNODES: ccpdest()
OPTIONS_MASK = DG | VC | VC_FAR


class Line:
    """TNN message buffer with putspa() column handling (column relative to `mark`)."""

    def __init__(self):
        self.buf = ''
        self.mark = 0

    def put(self, text: str):
        self.buf += text

    def set_mark(self):
        self.mark = len(self.buf)

    def spa(self, stop: int):
        missing = self.mark + stop - len(self.buf)
        if missing > 0:
            self.buf += ' ' * missing

    def text(self) -> str:
        return self.buf


# ---- small TNN put* helpers ---------------------------------------------------
def putid(call: str) -> str:
    return norm_call(call)


def putide(alias: str) -> str:
    """putide(): alias right-aligned in 6 columns."""
    alias = str(alias or '')[:6]
    return ' ' * (6 - len(alias)) + alias


def putalt(alias: str) -> str:
    return f'{alias}:' if alias else ''


def node_id(engine) -> str:
    return f'{putalt(engine.alias)}{putid(engine.node_call)}'


def connect_time(seconds: float) -> str:
    """Connect time as TNN shows it."""
    zeit = int(seconds)
    sec = zeit % 60
    zeit //= 60
    mins = zeit % 60
    zeit //= 60
    std = zeit % 24
    zeit //= 24
    if zeit > 0:
        return f'{zeit:2d}d,{std:2d}h'
    if std > 0:
        return f'{std:2d}h,{mins:2d}m'
    if mins > 0:
        return f'{mins:2d}m,{sec:2d}s'
    if sec > 0:
        return f'    {sec:2d}s'
    return ' '


def _putnod(node, options: int) -> str:
    """putnod()"""
    call = putid(node.call)
    if node.options:
        call = call.lower()             # INP node with options
    if not options & OPT_SSID_RANGE and node.alias:
        options |= OPT_ALIAS
    out = ''
    if options & OPT_ALIAS:
        out += putide(node.alias) + ':'
    if options & OPT_SSID_RANGE:
        base, ssid = split_call(node.call)
        out += f'{(base.lower() if node.options else base)[:6]:>6} {ssid:2d}-{node.ssid_high:<2d}'
    else:
        out += call
    return out


def _call_key(call: str) -> tuple:
    """Order of AX.25 addresses: base call padded to 6 with spaces, then the SSID as a number
    ('DB0AZ' < 'DB0AZ-1' < 'DB0AZA', 'X-2' < 'X-10')."""
    base, ssid = split_call(call)
    return f'{base:<6}', ssid


def _sorted_nodes(db):
    """NODES, DEST and 'R <call>' list the nodes by call, like TNN (TEST02/03 captures 22.12.,
    handbook example of NODES); the alias does not count."""
    return sorted(db.nodes.values(), key=lambda n: _call_key(n.call))


def _mask_match(text: str, mask: str) -> bool:
    """c6mtch(): '*' and '?' wildcards, case insensitive."""
    return fnmatch.fnmatchcase(str(text or '').upper(), mask)


# ---- NODES / DEST ---------------------------------------------------------------
def parse_nodes_filter(args: str) -> dict | None:
    """nodprm(): 'N [-]<qual>' [ '<'<neighbour> ] [ mask | name: | :name ]. None = no filter."""
    text = str(args or '').strip()
    flt = dict(minq=None, maxq=None, nbr='', mask='', on_call=False, on_alias=False)
    found = False
    pos = 0
    sign_max = False
    if text.startswith('-'):
        sign_max = True
        pos = 1
    digits = ''
    while pos < len(text) and text[pos].isdigit():
        digits += text[pos]
        pos += 1
    if digits and int(digits) // 10:
        found = True
        flt['maxq' if sign_max else 'minq'] = int(digits) // 10
    rest = text[pos:]
    if rest.startswith('<'):
        rest = rest[1:].strip()
        nbr = rest.split(' ', 1)[0]
        if nbr:
            flt['nbr'] = norm_call(nbr)
            found = True
            rest = rest[len(nbr):]
    rest = rest.strip()
    if rest:
        word = rest.split(' ', 1)[0]
        on_call = on_alias = False
        if word.startswith(':'):
            on_call, word = True, word[1:]
        elif ':' in word:
            on_alias, word = True, word.split(':', 1)[0]
        # handbook NODES <laufzeit> <name>: the name may be a call or an alias, '*' and '?' optional;
        # ':name' / 'name:' limit it to the call / alias part. Only a bare name alone is one node.
        if word and ('*' in word or '?' in word or on_call or on_alias or found):
            flt['mask'] = word.upper()
            flt['on_call'] = on_call or not on_alias
            flt['on_alias'] = on_alias or not on_call
            found = True
    return flt if found else None


GRID_WIDTH = 79        # TNN line length
GRID_GAP = '  '        # between two columns


def _node_parts(node, options: int, quality, best) -> tuple:
    """ one NODES / DEST entry in parts (left, sep, call, quality, port): left the alias or the base call (right
    aligned), call the call or the SSID range; quality/port only with 'N *', 'D *' and filters (None: without) """
    call = putid(node.call)
    if node.options:
        call = call.lower()             # INP node with options
    if options & OPT_SSID_RANGE:
        base, ssid = split_call(node.call)
        left, sep, right = (base.lower() if node.options else base)[:6], ' ', f'{ssid}-{node.ssid_high}'
    elif node.alias:
        left, sep, right = str(node.alias)[:6], ':', call
    else:
        left, sep, right = '', '', call
    if quality is None:
        return left, sep, right, None, None
    if quality > 0:
        q = f'{quality // 6000}min' if quality > 6000 else str(quality * 10)
        return left, sep, right, q, str(max(0, best.port_id))
    return left, sep, right, '-', '-'


def _grid(rows) -> str:
    """ PRIO 95 (bytes on the air): the entries in columns, each column as wide as its own entries need, aligned,
    no blank at the end of a line (MH, LMH, AXIP, DX list since R66); as many columns as fit in GRID_WIDTH """
    if not rows:
        return ''
    for n in range(min(len(rows), GRID_WIDTH // 2), 0, -1):
        cols = [rows[c::n] for c in range(n)]
        widths = [_col_widths(col) for col in cols]
        if n == 1 or sum(w[-1] for w in widths) + len(GRID_GAP) * (n - 1) <= GRID_WIDTH:
            break
    out = []
    for i in range(0, len(rows), n):
        cells = [_cell(row, widths[c]) for c, row in enumerate(rows[i:i + n])]
        out.append(GRID_GAP.join(f'{cell:<{widths[c][-1]}}' for c, cell in enumerate(cells)).rstrip(' '))
    return '\r'.join(out)


def _col_widths(col) -> tuple:
    """ (left, right, quality, port, cell) widths of one column """
    wl = max(len(r[0]) for r in col)
    wr = max(len(r[2]) for r in col)
    has_sep = any(r[1] for r in col)
    with_q = col[0][3] is not None
    wq = max(len(r[3]) for r in col) if with_q else 0
    wp = max(len(r[4]) for r in col) if with_q else 0
    cell = (wl + 1 if has_sep else 0) + wr + (wq + wp + 2 if with_q else 0)
    return wl, wr, wq, wp, has_sep, cell


def _cell(row, widths) -> str:
    left, sep, right, q, port = row
    wl, wr, wq, wp, has_sep, _cell_w = widths
    cell = (f'{left:>{wl}}' + (sep or ' ') if has_sep else '') + f'{right:<{wr}}'
    if q is not None:
        cell += f' {q:>{wq}}/{port:>{wp}}'
    return cell


def show_nodes(engine, args: str, dest: bool = False) -> tuple[str, str]:
    """show_nodes(). Returns (text, node call for a route test or '')."""
    options = DEST_OPTIONS if dest else NODES_OPTIONS
    header = 'Destinations (' if dest else 'Nodes ('
    args = str(args or '').strip()
    flt = parse_nodes_filter(args) if args else None
    db = engine.db
    with read_lock(db, 'cli', CLI_WAIT):
        if args and flt is None and args != '*':
            return _show_one_node(engine, args, options)
        show_all = args == '*' or flt is not None
        plus_quality = flt is not None or args == '*'
        lines = f'{node_id(engine)}> {header}{len(db.nodes)}/{db.max_nodes}):\r'
        rows = []
        via = db.route_index()      # PRP-120: x50 (9100 nodes x 1150 links) took 4.7 s, every link per node
        for node in _sorted_nodes(db):
            if node.hidden and not show_all:
                continue
            quality, best = db.find_best(node.call, options & OPTIONS_MASK, candidates=via.get(node.call, ()))
            if best is None and not show_all:
                continue        # 'N *', 'D *' and filters: a node without such a way shows '-/-' (TNN 'D *')
            if flt is not None:
                if flt['nbr'] and (best is None or best.call != flt['nbr']):
                    continue
                if flt['mask']:
                    # 'N :*-4': a mask with an SSID compares the whole call, else the base call (CLI>NETROM-23 #7)
                    target = node.call if '-' in flt['mask'] else node.call.split('-')[0]
                    ok = (flt['on_call'] and _mask_match(target, flt['mask'])) or \
                         (flt['on_alias'] and _mask_match(node.alias, flt['mask']))
                    if not ok:
                        continue
                if quality > 0:
                    if flt['minq'] is not None and quality < flt['minq']:
                        continue
                    if flt['maxq'] is not None and quality > flt['maxq']:
                        continue
            elif quality == 0:
                continue
            rows.append(_node_parts(node, options, quality if plus_quality else None, best))
        text = lines + _grid(rows) + '\r'
    if not dest and (not args or args == '*'):
        text += _local_line(engine, show_all=args == '*')
    return text, ''


def _local_line(engine, show_all: bool) -> str:
    """NODES: the PoPT stations of this host, targets of the local interlink (user decision
    N18/6: in NODES with the CLI type, no own command). Hidden ones only with 'NODES *'."""
    get = getattr(engine, 'local_stations', None)
    if get is None:
        return ''
    try:
        stations = get()
    except Exception:
        logger.exception('Routing CLI: local station list failed')
        return ''
    from core.routing.local_link import NO_TARGET_CLI, station_str
    items = [f"{station_str(st)}({st['cli']})" for st in stations
             if st['enabled'] and st['cli'] not in NO_TARGET_CLI and (show_all or not st['hidden'])]
    if not items:
        return ''
    out, line = '', 'Local:'
    for item in items:
        if len(line) + 1 + len(item) > 79:
            out += line + '\r'
            line = '      '
        line += ' ' + item
    return out + line + '\r'


def _no_entry(engine, word: str) -> str:
    """'No entry for: <word>' in one line of at most 79 characters (a long input is cut with '...')."""
    head = f'{node_id(engine)}> No entry for: '
    room = max(10, 79 - len(head))
    if len(word) > room:
        word = word[:room - 3] + '...'
    return f'{head}{word}\r'


def _show_one_node(engine, args: str, options: int) -> tuple[str, str]:
    """show_nodes() for one node: 'Routes to ...' and the route test."""
    db = engine.db
    word = args.split(' ', 1)[0]
    all_routes = '*' in args
    mask = OPTIONS_MASK
    node = db.find_alias(word) if options & OPT_ALIAS else None
    if node is None:
        node = db.nodes.get(norm_call(word))
        if node is None:
            node = db.find_node(word)
            if node is not None:
                mask = VC | VC_FAR          # only a FlexNet SSID range matched
    if node is None:
        return _no_entry(engine, word.upper()), ''
    _q, best = db.find_best(node.call, options & mask)
    if best is None:                        # NONODESFIX
        return _no_entry(engine, putid(word)), ''
    out = Line()
    if not mask & DG:
        out.put(f'Routes to {putid(word)}')
    else:
        out.put('Routes to ' + _putnod(node, options & ~OPT_ALIAS))
        if node.ip:
            out.put(f' ({node.ip})')
    out.put('\r---T[ms]----RxT----TxT--LT-Mode-Obc-----RTT-Po-Route------------------------')
    quality = 0
    for peer in db.peers:
        if not peer.options & (options & OPTIONS_MASK):
            continue
        if not mask & DG and peer.typ != FLEXNET:
            continue
        entry = peer.routes.get(node.call)
        if entry is None:
            continue
        route_quality = entry.quality
        quality = db.getquality(route_quality, peer)
        if not quality and not all_routes:
            continue
        out.set_mark()                      # TNN sets l4time before the CR
        out.put('\r')
        if peer.typ == FLEXNET:
            out.put('- ' if entry.reported_quality else '> ')
        else:
            out.put(('> ' if peer is best else '  ') if quality else '- ')
        out.put(f'{quality * 10:6d} {route_quality * 10:6d} ')
        out.put('UPDATE ' if entry.reported_quality == DIRTY else f'{entry.reported_quality * 10:6d} ')
        out.put(f"{entry.lt:3d} {'DG' if peer.typ <= NETROM else 'VC':>4} {entry.timeout:3d} "
                f'{peer.quality * 10:7d} {max(0, peer.port_id):2d}')
        out.spa(48)
        out.put(putid(peer.call) + ''.join(' ' + putid(d) for d in peer.digis))
    out.put('\r')
    test_call = ''
    bq, best = db.find_best(node.call, options & mask)
    if bq and best.typ >= LOCAL:
        out.put(f'\r{node_id(engine)}> {putid(engine.node_call)} <local>\r\r')
    elif best.typ <= NETROM or best.typ == FLEXNET:
        test_call = node.call
    return out.text(), test_call


# ---- ROUTES -----------------------------------------------------------------------
def _links_max(peers) -> int:
    """'(n/32)' as in the TNN manual's ROUTES example; PoPT has no fixed table of 32, so more links show n/n"""
    return max(32, len(peers))


def _routes_head(engine, printver: bool) -> str:
    db = engine.db
    return (f'Routes of {node_id(engine)} ({len(db.peers)}/{_links_max(db.peers)})\r'
            'Node------SSID--Typ-Po--Dst/Rou---L3SRTT[ms]---MaxT[ms]-State--'
            + ('Software/Version\r' if printver else 'Route----Contime\r'))


def _putquality(qual: int, right: bool) -> str:
    """putquality() with ROUTESMOD_L3RTTSHOW (qual / 10)."""
    if right:
        return f' {qual // 10:6d}' if qual else '   ----'
    return f'{qual // 10:<6d} ' if qual else '----   '


def _numroutes(db) -> dict:
    """ peer call -> number of nodes whose best way goes over it. PRP-120: once for the table, not once per
    link (x10, 230 links x 1820 nodes: ROUTES took 27 s in the core thread, x50 over 90 s) """
    count = {}
    via = db.route_index()
    for node in db.nodes.values():
        quality, best = db.find_best(node.call, OPTIONS_MASK, candidates=via.get(node.call, ()))
        if best is not None and quality:
            count[best.call] = count.get(best.call, 0) + 1
    return count


def _version_text(peer) -> tuple[str, str]:
    """putrou(printver): (text at column 58, text at column 65)."""
    if peer.typ == NETROM:
        return '', 'NET/ROM (UI)'
    if peer.typ == THENET:
        return '', 'THENET (UI)'
    if peer.typ == INP:
        return '', 'INP Node'
    if peer.typ == TNN:
        version = int(peer.version) if str(peer.version).isdigit() else 0
        return '', f'TNN V{version // 100}.{version % 100} (I) '
    if peer.typ == FLEXNET:
        version = int(peer.version) if str(peer.version).isdigit() else 0
        name = {0: 'FlexNet', 1: 'BayCom', 2: 'Digiware', 3: 'TheNetNode', 4: 'SNet', 5: '(X)Net'}.get(
            version & 0x07, 'unknown')
        if version:
            name += f' V{(version >> 8) // 10}.{(version >> 8) % 10}'
        return name, ''
    return '', ''


def putrou(engine, peer, printver: bool, numroutes: dict = None) -> str:
    db = engine.db
    if numroutes is None:
        numroutes = _numroutes(db)
    out = Line()
    out.put(putid(peer.call))
    out.spa(10)
    if peer.typ == FLEXNET:
        _base, ssid = split_call(peer.call)
        out.put(f'{ssid:2d}-{peer.ssid_high:<2d}')
    else:
        out.spa(11)
        out.put(f'{split_call(peer.call)[1]:2d}')
    out.spa(17)
    code = TYPE_CODES.get(peer.typ, '?')
    out.put(f'{code:<2.2s} {max(0, peer.port_id):2d} {peer.num_routes:4d}/{numroutes.get(peer.call, 0):<4d}')
    if peer.conn is not None:
        state = 'conn. ' if peer.link_state == 'up' else 'setup '
    elif peer.typ in MEASURED_LOCAL and peer.quality > 0:
        state = 'active'
    else:
        state = '      '
    if peer.typ != LOCAL:
        if peer.typ == THENET and peer.quality:
            out.put(f'   Qual:{peer.quality}')
        else:
            out.put(_putquality(peer.my_quality, True) + '/')
            out.put(_putquality(peer.his_quality if peer.my_quality else 0, False))
    out.spa(40)
    out.put(f'{int(peer.maxtime) * 10:8d} ' if peer.typ in (INP, FLEXNET) else '         ')
    out.spa(52)
    out.put(state + ' ')
    if peer.typ == LOCAL:
        out.put('    ')
    if not printver:
        out.put(''.join(putid(d) + ' ' for d in peer.digis))
        if peer.contime and state.strip():
            out.spa(72)
            out.put(connect_time(time.time() - peer.contime))
    else:
        at58, at65 = _version_text(peer)
        if at58:
            out.spa(58)
            out.put(at58)
        out.spa(65)
        out.put(at65)
    return out.text().rstrip(' ') + '\r'


def show_routes(engine, printver: bool = False, only: str = '') -> str:
    """only: 'R * <call>' shows the version line of this link alone (CLI>NETROM-23 #7)"""
    only = norm_call(only) if only else ''
    with read_lock(engine.db, 'cli', CLI_WAIT):
        numroutes = _numroutes(engine.db)
        return _routes_head(engine, printver) + ''.join(
            putrou(engine, peer, printver, numroutes) for peer in engine.db.peers if not only or peer.call == only)


def show_routes_via(engine, call: str) -> str:
    """ROUTESMODVIANODES: one link and all nodes routed over it."""
    db = engine.db
    with read_lock(db, 'cli', CLI_WAIT):
        peer = db.find_peer(call)
        if peer is None:
            return _routes_head(engine, False) + 'Call does not stand in the links List!\r'
        text = _routes_head(engine, False) + putrou(engine, peer, False)
        text += f'\rAll Nodes over {putid(peer.call)} to be geroutet to show:\r'
        width = 0
        for node in _sorted_nodes(db):
            quality, best = db.find_best(node.call, OPTIONS_MASK)
            if best is None or not quality or best.call != peer.call:
                continue
            text += putid(node.call)
            length = len(putid(node.call)) + 16
            width += length
            if width + length < 169:
                text += ' ' * ((79 % length) // (79 // length))
            else:
                text += '\r'
                width = 0
        return text + '\r'


def l4para_text(peer) -> str:
    """RoutesL4Para() answer."""
    return ('L4-Parameter:\r--Call----Quality---ConStatus--\r'
            f'{putid(peer.call):<9s} {peer.quality:<3d}       {int(peer.constatus):<1d}\r')


# ---- LINKS ------------------------------------------------------------------------
def _learned_alias(db, peer) -> str:
    """ a link without its own alias: the one the neighbour reports for itself (NODES header, L3RTT, INP RIF),
    as TNN shows it (e.g. AutoRoute links); a configured alias always wins. Lock held. """
    node = db.nodes.get(peer.call)
    return (node.alias or '') if node is not None else ''


def show_links(engine, sysop: bool) -> str:
    db = engine.db
    with read_lock(db, 'cli', CLI_WAIT):
        text = 'Syntax: L +/- TYP PORT ALIAS:CALL[-*] [Digi1 [Digi2]] [INFO=<text>]\r' if sysop else ''
        peers = list(db.peers)
        text += f'Links of {node_id(engine)} ({len(peers)}/{_links_max(peers)})\r'
        text += 'Type-Port--Alias:Call------Route--------------Info------------------------\r'
        for peer in peers:
            out = Line()
            out.put(f'{TYPE_CODES.get(peer.soll_typ, "?"):<2.2s}  ')
            out.spa(6)
            out.put(f'{max(0, peer.port_id):2d}  ')
            alias = peer.alias or _learned_alias(db, peer)
            if peer.hidden and not alias.startswith('#'):
                alias = '#' + (alias or peer.call.split('-')[0])[:5]      # like the node alias
            out.put(putide(alias) + ':' + putid(peer.call))
            if peer.digis:
                out.spa(27)
                out.put(' '.join(putid(d) for d in peer.digis))
            out.spa(46)
            info = peer.info or ''
            if not peer.enabled:
                info = ('(disabled) ' + info).strip()
            out.put(info)
            text += out.text().rstrip(' ') + '\r'
        return text


# ---- PARMS / L4PARMS ------------------------------------------------------------
def show_parms(name: str, table, params: dict, limits: dict, number: int = 0) -> str:
    """ccp_par()"""
    if number:
        for num, label, key in table:
            if num == number:
                low, high = limits.get(key, (0, 0))
                return f'{name}{num}: {label} = {int(params.get(key, 0))} ({low}...{high})\r'
    text = name
    col = 0
    for i, (num, label, key) in enumerate(table):
        if col >= 3:
            text += '\r'
            col = 0
        elif col:
            text += '    '
        text += f'{num:02d}:{label:<12s} {int(params.get(key, 0)):5d}'
        col += 1
    return text + '\r'


# ---- L3MHEARD -------------------------------------------------------------------
def show_l3heard(engine, args: str = '') -> str:
    """ccp_mh(&l3heard), TNN list format (MH-Default 0)."""
    heard = engine.l3heard
    args = str(args or '').strip()
    num, call, mask = 10, '', ''
    if args == '*':
        num = heard.max
    elif args.isdigit() and int(args):
        num = int(args)
    elif args:
        if '*' in args or '?' in args:
            mask, num = args.upper(), heard.max
        else:
            call, num = norm_call(args), heard.max
    with read_lock(engine.db, 'cli', CLI_WAIT):
        entries = heard.newest_first()
        text = f'{node_id(engine)}> MHEARD ({len(heard.entries)}/{heard.max})\r'
        text += 'Date     Time  Port                Rx         Tx    Call\r'
        shown = 0
        for entry in entries:
            if shown >= num:
                break
            if call and entry.call.split('-')[0] != call.split('-')[0]:
                continue
            if mask and not _mask_match(entry.call, mask):
                continue
            stamp = time.strftime('%d.%m.%y %H:%M', time.localtime(entry.last))
            port = f'(P{entry.port_id})'
            text += f'{stamp} {port}{" " * max(0, 10 - len(port))} [{entry.rx_bytes:10d},{entry.tx_bytes:10d}] ' \
                    f'{entry.call}\r'
            shown += 1
        return text


# ---- ROUTING CHECK (PoPT, Phase 7) -------------------------------------------------
CHECK_STATE_TEXT = {'ok': 'ok', 'suspect': 'suspect', 'dead': 'dead'}


def _fmt_gap(sec) -> str:
    try:
        sec = int(round(float(sec)))
    except (TypeError, ValueError):
        return '?'
    return f'{sec // 60} min' if sec >= 60 and sec % 60 == 0 else (f'{sec / 60:.1f} min' if sec >= 60 else f'{sec} s')


def show_check(snap: dict) -> str:
    """Route check status: switches, budget, suspect/dead ways, failed segments."""
    cfg = snap.get('cfg', {})
    onoff = lambda key: 'on' if cfg.get(key) else 'off'
    lines = [
        f"Route check: passive {onoff('passive')}, on demand {onoff('on_demand')}, cyclic {onoff('cyclic')}, "
        f"effect {onoff('effect')}, verify {onoff('verify')}, backoff {onoff('backoff')}",
        f"Lock:        {cfg.get('max_block', 120)} min (backoff up to {cfg.get('backoff_max', 1440)} min), "
        f"probation x{cfg.get('probation_factor', 4)}, {cfg.get('probation_step', 10)} min per step",
        f"Recheck:     every {_fmt_gap(snap.get('recheck_gap'))} while suspect "
        f"({'set' if cfg.get('recheck_min') else 'automatic'}: "
        f"{cfg.get('fail_count', 3)} checks in {cfg.get('fail_window', 30)} min, at least {cfg.get('min_gap', 60)} s)",
        f"Cyclic:      " + (f"every {cfg['cyclic_gap']} s (own gap)" if cfg.get('cyclic_gap') else
                            f"{cfg.get('min_gap', 60)} s after every check (minimum gap)")
        + f", each destination every {cfg.get('per_dest', 6)} h",
        f"Links:       {' '.join(cfg.get('links') or ()) or 'all'}",     # R78 audit A8
        f"Budget:      {snap.get('used', 0)}/{snap.get('budget', 0)} bytes/h automatic, manual {snap.get('used_manual', 0)} "
        f"bytes/h apart, sent auto {snap['sent']['auto']} manual {snap['sent']['manual']}, "
        f"waiting: {snap.get('pause') or '-'}",
    ]
    pairs = [p for p in snap.get('pairs', []) if p['state'] != 'ok']
    for dest, nbr in snap.get('manual', []):
        lines.append(f"  {dest:<9} via {nbr:<9} blocked (manual)")
    if pairs:
        verify = {(v['dest'], v['nbr']): v['due'] for v in snap.get('verify', [])}
        clock = lambda ts: time.strftime('%H:%M', time.localtime(ts)) if ts else ''
        lines.append('Destination  Neighbour  State           Fails  Since  Until')
        for pair in pairs:
            state, until = pair['state'], ''
            if state == 'dead':
                state = 'dead, blocked' if pair['blocked'] else 'dead, ignored'
                until = clock(pair.get('until'))
                if pair.get('level'):
                    state += f" {2 ** pair['level']}x"
            elif state == 'probation':
                state = f"probation x{pair.get('factor', 0)}"
                until = clock(pair.get('step_until'))
            elif (pair['dest'], pair['nbr']) in verify:
                state = 'suspect, verify'
                until = clock(verify[(pair['dest'], pair['nbr'])])
            lines.append(f"{pair['dest']:<12} {pair['nbr']:<10} {state:<16} {pair['fails']:>2}  "
                         f"{clock(pair['since']):<5}  {until}")
    elif not snap.get('manual'):
        lines.append('No suspect or dead ways.')
    for seg in snap.get('segments', []):
        lines.append(f"Probably failed: {seg['a']} - {seg['b']} ({', '.join(seg['dests'])})")
    return '\r'.join(lines) + '\r'


# ---- ROUTING AUTO (autorouting, TNN L4AUTO) -----------------------------------------
AUTO_MODE_TEXT = {0: 'off', 1: 'THENET', 2: 'INP', 3: 'FlexNet', 4: 'all'}


def show_auto(snap: dict) -> str:
    """Autorouting: port modes, filters, auto links and the last refused stations."""
    cfg = snap.get('cfg', {})
    ports = cfg.get('ports', {})
    modes = ', '.join(f'P{p}={AUTO_MODE_TEXT.get(m, m)}' for p, m in sorted(ports.items())) or 'off'
    km = f"max {fmt_distance(cfg.get('max_km'), decimals=0)}" if cfg.get('max_km') else 'no distance limit'
    lines = [
        f"Autorouting: {modes}" if cfg.get('enabled', True) else f"Autorouting: OFF (global switch; ports {modes})",
        f"Filter:      {km}, unknown distance {'accepted' if cfg.get('unknown') else 'refused'}, "
        f"max {cfg.get('max_links')} links, removed after {cfg.get('idle_min')} min without link",
        f"C-Text:      held on auto ports, " + (', '.join(f'P{p}={v}s' for p, v in sorted(
            (cfg.get('ctext_hold') or {}).items())) or 'by port type (IP 3 s, radio <=1200 Bd 15 s, else 6 s)'),
        f"Locks:       export {'on' if cfg.get('lock_export') else 'off'}, "
        f"transit {'on' if cfg.get('lock_transit') else 'off'} (auto links against all other links)",
    ]
    links = snap.get('links', [])
    if links:
        lines.append(f"Call       Port Type  {distance_unit():<6} Source  State       Routes")
        for link in links:
            dist = f"{to_display_distance(link['km']):.0f}" if link.get('km') is not None else '?'
            lines.append(f"{link['call']:<10} {link['port_id']:>4} {link['typ']:<5} {dist:<6} "
                         f"{link['source']:<7} {link['link_state']:<11} {link['num_routes']}")
    else:
        lines.append('No auto links.')
    refused = snap.get('refused', [])[-10:]
    if refused:
        lines.append('Refused:')
        for entry in refused:
            dist = f" {fmt_distance(entry['km'], decimals=0)}" if entry.get('km') is not None else ''
            lines.append(f"  {entry['call']:<10} P{entry['port_id']} {entry['reason']}{dist} "
                         f"({entry['source']}, {entry['count']}x)")
    return '\r'.join(lines) + '\r'


def show_flaps(rows: list, hours: int, rest: int = 0) -> str:
    """ROUTING FLAP: nodes lost and learned again within 10 min, rows = [(node, flaps, link)]."""
    if not rows:
        return f'No flapping nodes in the last {hours} h.\r'
    lines = [f'Flapping nodes, last {hours} h (lost and back within 10 min):',
             'Node       Flaps  Via']
    for node, count, link in rows:
        lines.append(f'{node:<10} {count:>5}  {link or "-"}')
    if rest:
        lines.append(f'+ {rest} flap(s) of other nodes')
    return '\r'.join(lines) + '\r'


def show_flap_damp(view: dict, now: float = None) -> str:
    """NETROM-110: state of the flap damping and the damped links (ROUTING FLAP, ROUTING FLAP DAMP)"""
    now = time.time() if now is None else now
    cfg = (view or {}).get('cfg') or {}
    rows = (view or {}).get('rows') or []
    if not cfg.get('on'):
        return 'Flap damping: off.\r'
    lines = [f"Flap damping: on, from {cfg.get('flaps')} flaps in {cfg.get('window')} min, "
             f"x{cfg.get('factor')} (max x{cfg.get('factor_max')}), halved every {cfg.get('step')} min."]
    if not rows:
        lines.append('No damped links.')
    else:
        lines.append('Damped link  Port Factor Flaps Since  Next step')
        for row in rows:
            lines.append(f"{row['call']:<12} {row['port']:>4} {'x' + str(row['factor']):>6} {row['flaps']:>5} "
                         f"{_lock_time(row['since'], now):<6} {_lock_time(row['next'], now)}")
    return '\r'.join(lines) + '\r'


# ---- ROUTING LOCKS (PRIO 10: export/transit/route locks, same data as the GUI) -------
LOCK_MARKS = ('Marks: E< gets not all nodes, E> its nodes held back, T transit lock,',
              '       Rn blocked ways, Pn ways on probation, Fxn flap-damped link')


def _lock_time(ts, now: float) -> str:
    """'start' (lock older than PoPT), HH:MM today, else DD.MM. HH:MM."""
    if ts is None:
        return 'start'
    if not ts:
        return ''
    local = time.localtime(ts)
    if time.localtime(now)[:3] == local[:3]:
        return time.strftime('%H:%M', local)
    return time.strftime('%d.%m. %H:%M', local)


def _lock_text(e: dict) -> str:
    kind = e['kind']
    if kind == 'export' and e.get('self_only'):
        return f"{e['other']} exports only itself"
    if kind == 'export':
        text = f"{e['link']} gets none via {e['other']}"
        return text + (' (both ways)' if e.get('both') else '')
    if kind == 'transit' and e.get('self_only'):
        return f"{e['link']} only own traffic"
    if kind == 'transit':
        return f"{e['link']} <> {e['other']}"
    if kind == 'penalty':
        return f"{e['dest']} via {e['via']} x{e.get('factor', 0)}"
    if kind == 'flap':
        return f"{e['link']} port {e.get('port', '')} damped x{e.get('factor', 0)}"
    return f"{e['dest']} via {e['via']}"


def show_locks(locks: dict, call: str = '', now: float = None, is_link: bool = None) -> str:
    """ROUTING LOCKS [call]: per link and destination the short marks, then every lock with
    source and time (core/routing/locks.py). call: only the locks that concern this station
    (is_link: call is a configured link, so the '*' locks of auto links concern it too)."""
    from core.routing.locks import for_call
    now = time.time() if now is None else now
    locks = locks or {}
    call = norm_call(call) if call else ''
    entries = for_call(locks, call, is_link) if call else list(locks.get('entries', []))
    if not entries:
        return f'No locks for {call}.\r' if call else 'No locks.\r'
    links = {k: v for k, v in locks.get('links', {}).items() if v.get('codes') and (not call or k == call)}
    dests = {k: v for k, v in locks.get('dests', {}).items() if v.get('codes') and (not call or k == call)}
    lines = list(LOCK_MARKS)
    if links:
        lines.append('Link       Marks')
        lines += [f'{k:<10} {v["codes"]}' for k, v in sorted(links.items())]
    if dests:
        lines.append('Destination Marks      Via')
        lines += [f'{k:<11} {v["codes"]:<10} {" ".join(v.get("vias", []))}' for k, v in sorted(dests.items())]
    lines.append('Kind     Source    Lock                            Since        Until')
    for e in entries:
        until = ''
        if e['source'] in ('check', 'flap_damp') and e.get('until'):
            until = _lock_time(e['until'], now)
            if e.get('level'):
                until += f" ({2 ** int(e['level'])}x)"
        lines.append(f"{e['kind']:<8} {e['source']:<9} {_lock_text(e):<31} "
                     f"{_lock_time(e.get('since'), now):<12} {until}".rstrip())
    return '\r'.join(lines) + '\r'


def show_lock_log(entries: list) -> str:
    """ROUTING CHECK LOCKLOG [n] (NETROM-119): newest first"""
    if not entries:
        return 'Lock log: no entries.\r'
    lines = [f'Lock log, newest first ({len(entries)}):', 'Time             Source Dest      Link         Old->New  Reason']
    lines += [fmt_line(entry) for entry in entries]
    return '\r'.join(lines) + '\r'
