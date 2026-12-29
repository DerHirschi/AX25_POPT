"""
P159 (KOORDINATION>WEB-48/49): text of the CLI command MAP - pure functions from one plain data dict to lines.
7-bit ASCII, at most 79 characters per line (cli_status_fmt.to_text cuts), fixed English keywords like STAT.

data = {
  'call': str, 'alias': str, 'cli': str, 'sysop': str, 'loc': str, 'qth': str, 'version': str,
  'uptime_s': seconds or None, 'clock': str ('28.12.26 20:15'),
  'ports': [{'id', 'name', 'typ', 'kind' 'radio'|'ip', 'up': bool}] or None (no data),
  'router': bool (routing engine on), 'links': cli_map_data.peer_rows() or None (router off / no data yet),
  'fwd': cli_map_data.fwd_rows() or None (no BBS),
  'access': cli_map_data.access_rows(),
  'units': unit config for fmt_distance (optional),
}
The rows are already filtered for the user (sysop or not); this module only decides what columns a sysop
sees in addition (hidden marks, the 'shown to' column, the fail time of a forward partner).
"""
from cli.cli_map_data import safe_text
from cli.cli_status_fmt import LINE_WIDTH, NONE_TXT, Column, clip, fmt_age, fmt_uptime, header_line, limit, table
from cli.cli_units import fmt_distance

OVERVIEW_ROWS = 6                   # ports/links/fwd/access rows in the overview, the rest: '+n more (MAP X)'
SUBS = ('PORTS', 'LINKS', 'FWD', 'ACCESS', 'SCHEMA')   # SCHEMA: sysop only (cli_map_schema, F4)
MORE_LINE = ' More: MAP PORTS | LINKS | FWD | ACCESS                       HELP MAP'

_PORT_W = 22                        # ' [0] 2m-1200   up  --+'
_MID_W = 20                         # '---[  MD1NOD-3  ]---'


def _state(up) -> str:
    return 'up' if up else 'off'


def _link_state(state: str) -> str:
    return {'up': 'up', 'down': 'down', 'connecting': 'conn'}.get(state, state or NONE_TXT)


def head(data) -> list:
    call = safe_text(data.get('call'), 10) or NONE_TXT
    alias = safe_text(data.get('alias'), 6)
    left = '=== {}{} '.format(call, ' ({})'.format(alias) if alias else '')
    right = ' {} ==='.format(safe_text(data.get('clock'), 16)) if data.get('clock') else ' ==='
    line = left + '=' * max(3, LINE_WIDTH - 1 - len(left) - len(right)) + right
    sysop = safe_text(data.get('sysop'), 28) or NONE_TXT
    loc = safe_text(data.get('loc'), 10) or NONE_TXT
    qth = safe_text(data.get('qth'), 20) or NONE_TXT
    station = '{} {}'.format(safe_text(data.get('version'), 16), safe_text(data.get('cli'), 6)).strip()
    return [clip(line),
            clip(' Sysop  : {:<24.24} Locator: {:<8} QTH: {}'.format(sysop, loc, qth)),
            clip(' Station: {:<24.24} Uptime : {}'.format(station or NONE_TXT, fmt_uptime(data.get('uptime_s'))))]


def _bus(rows: int, items: int, mid: int, at: int) -> str:
    """ bus character in row 'at' for a column with 'items' entries from row 0 and the station in row mid """
    if items <= 0:
        return ' '
    first, last = 0, items - 1
    if at < min(first, mid) or at > max(last, mid):
        return ' '
    if at <= last or at == mid:
        return '+'
    return '|'


def graphic(data, sysop: bool) -> list:
    """ ports on the left, the station in the middle, link partners on the right; at most OVERVIEW_ROWS each """
    ports = list(data.get('ports') or [])
    links = list(data.get('links') or [])
    more_p = max(0, len(ports) - OVERVIEW_ROWS)
    more_l = max(0, len(links) - OVERVIEW_ROWS)
    ports, links = ports[:OVERVIEW_ROWS], links[:OVERVIEW_ROWS]
    rows = max(len(ports), len(links), 1)
    mid = (rows - 1) // 2
    call = safe_text(data.get('call'), 10) or NONE_TXT
    title = '   Ports' + ' ' * (_PORT_W - 8) + '{:^{w}}'.format('Station', w=_MID_W) + '   Links'
    lines = [clip(title)]
    for at in range(rows):
        if at < len(ports):
            p = ports[at]
            left = '{:>4} {:<9.9} {:<4}'.format('[{}]'.format(safe_text(p.get('id'), 2)), safe_text(p.get('name'), 9),
                                                _state(p.get('up')))
            left = left.ljust(_PORT_W - 3) + '--'
        else:
            left = ' ' * (_PORT_W - 1)
        left += _bus(rows, len(ports), mid, at)
        if at == mid:
            middle = '---[ {:^10} ]---'.format(call)
        else:
            middle = ' ' * _MID_W
        bus_r = _bus(rows, len(links), mid, at)
        if at < len(links):
            k = links[at]
            quality = 'q{:>3}'.format(k['quality']) if isinstance(k.get('quality'), int) else 'q  -'
            mark = ' hidden' if sysop and k.get('hidden') else (' disabled' if sysop and not k.get('enabled', True)
                                                               else '')
            right = '+-- {:<9.9} {:<2} {} {}{}'.format(k.get('call', ''), k.get('typ', ''), quality,
                                                     _link_state(k.get('state')), mark)
        elif at == mid and not links:
            right = '--- (no links)' if data.get('links') is not None else (
                '--- (no data yet)' if data.get('router') else '--- (router off)')
        else:
            right = bus_r
        lines.append(clip((left + middle + right).rstrip()))
    if more_p or more_l:
        lines.append(clip('{:<42}{}'.format(' +{} more (MAP PORTS)'.format(more_p) if more_p else '',
                                            ' +{} more (MAP LINKS)'.format(more_l) if more_l else '').rstrip()))
    return lines


def ports_table(data) -> list:
    ports = data.get('ports')
    if ports is None:
        return [' Ports: no data']
    cols = [Column(' #', 3, '>'), Column('Name', 10), Column('Type', 12), Column('Kind', 6), Column('State', 5)]
    rows = [(safe_text(p.get('id'), 3), safe_text(p.get('name'), 10), safe_text(p.get('typ'), 12),
             safe_text(p.get('kind'), 6), _state(p.get('up'))) for p in ports]
    return table(cols, rows) if rows else [' Ports: none']


def links_table(data, sysop: bool) -> list:
    links = data.get('links')
    if links is None:
        return [' Links: no data yet, try again'] if data.get('router') else [' Links: router off']
    cols = [Column(' Call', 10), Column('Type', 4), Column('Qual', 4, '>'), Column('Port', 4, '>'),
            Column('State', 5), Column('Note', 9, sysop_only=True)]
    rows = [(' ' + k.get('call', ''), k.get('typ', ''), k['quality'] if isinstance(k.get('quality'), int) else NONE_TXT,
             k.get('port_id') if k.get('port_id') is not None else NONE_TXT, _link_state(k.get('state')),
             'hidden' if k.get('hidden') else ('disabled' if not k.get('enabled', True) else ''))
            for k in links]
    return table(cols, rows, sysop=sysop) if rows else [' Links: none']


def _port_name(data, port_id) -> str:
    for p in data.get('ports') or ():
        if p.get('id') == port_id:
            return '[{}] {}'.format(safe_text(port_id, 2), safe_text(p.get('name'), 9))
    return '[{}]'.format(safe_text(port_id, 2)) if port_id is not None else NONE_TXT


def fwd_table(data, sysop: bool, now=None) -> list:
    fwd = data.get('fwd')
    if fwd is None:
        return [' FWD: no BBS']
    cols = [Column(' FWD partner', 12), Column('Locator', 8), Column('QTH', 16), Column('Dist', 7, '>'),
            Column('Dir', 3), Column('Way', 14), Column('Fail', 5, sysop_only=True)]
    rows = []
    for f in fwd:
        fail = ''
        if f.get('fail') and now:
            fail = fmt_age(now - f['fail'])
        rows.append((' ' + f.get('call', ''), f.get('loc') or NONE_TXT, f.get('qth') or NONE_TXT,
                     fmt_distance(f.get('km'), data.get('units')) or NONE_TXT, f.get('dir') or NONE_TXT,
                     _port_name(data, f.get('port_id')), fail))
    return table(cols, rows, sysop=sysop) if rows else [' FWD: no partners']


def access_table(data, sysop: bool) -> list:
    access = data.get('access') or []
    if not access:
        return [' Access: none public'] if not sysop else [' Access: none configured']
    cols = [Column(' Access', 18), Column('State', 5), Column('Shown to', 10, sysop_only=True),
            Column('Public address', 40)]
    rows = [(' ' + a.get('label', ''), _state(a.get('on')), 'everybody' if a.get('public') else 'sysop only',
             a.get('addr') or NONE_TXT) for a in access]
    lines = table(cols, rows, sysop=sysop)
    if sysop:
        lines.append(' Not public is never shown to other users. Change: Settings > General.')
    return lines


def _section(title: str) -> str:
    return clip(' {} {}'.format(title, '-' * (LINE_WIDTH - 3 - len(title))))


def overview(data, sysop: bool, now=None) -> list:
    """ MAP without argument: one page """
    lines = head(data) + [''] + graphic(data, sysop) + ['']
    lines.append(_section('FWD'))
    lines += limit(fwd_table(data, sysop, now), OVERVIEW_ROWS + 1, 'MAP FWD')
    lines.append(_section('Access'))
    lines += limit(access_table(data, sysop), OVERVIEW_ROWS + 1, 'MAP ACCESS')
    lines.append(MORE_LINE)
    return [clip(line) for line in lines]


def part(sub: str, data, sysop: bool, now=None) -> list:
    """ MAP PORTS | LINKS | FWD | ACCESS """
    call = safe_text(data.get('call'), 10) or NONE_TXT
    body = {'PORTS': lambda: ports_table(data), 'LINKS': lambda: links_table(data, sysop),
            'FWD': lambda: fwd_table(data, sysop, now), 'ACCESS': lambda: access_table(data, sysop)}[sub]()
    return [header_line(' MAP {} {}'.format(sub, call), safe_text(data.get('clock'), 16))] + [clip(x) for x in body]


def resolve_sub(word: str) -> str:
    """ 'p' / 'POR' -> 'PORTS', 'f' -> 'FWD'; '' for nothing; None for an unknown word """
    word = (word or '').strip().upper()
    if not word:
        return ''
    hits = [sub for sub in SUBS if sub.startswith(word)]
    return hits[0] if len(hits) == 1 else None
