"""
USER command (TNN 'USER'): text of the connection list, built from plain rows. No Tk, no core
imports; the collectors (connection manager, NET/ROM, converse, telnet) hand over rows, this module
only filters and formats. Every line is ASCII and at most 79 characters (cli_status_fmt).

Row (dict), all keys optional:
    kind        'l2' | 'l4' | 'local' | 'host'
    port        port number (l2), None otherwise
    up          uplink call (who came in), e.g. 'MD1ABC'
    via         l4: 'ALIAS:NODE' of the partner node; host: 'Telnet', 'Host' ...
    target      where the uplink is now: 'Node', 'BBS', 'Conv 5', 'Circuit(DBX:MD9XYZ)',
                'Local(BBS:MD2BOX)', '1 MD1JKL' (L2 downlink) ...
    target_sysop  richer target text for the sysop (hidden local alias, task names)
    state       'con' (<-->), 'setup' (<..>), 'out' (==>, outgoing without uplink)
    own         True for the connection of the asking user ('>' in column 1)
    digi        True: PoPT only digipeats (only in 'U L' / 'U +')
    sysop_only  True: the whole row only for the sysop (tasks, beacons, forward tasks)
    host        IP/AXIP address, only ever shown to the sysop
    l2 / l4 / host tables: st, rx, tx, re, win, rtt (s), rx_bytes, tx_bytes, time (s)
    calls       extra calls for the filters (e.g. downlink, partner node)
"""
import fnmatch
import time

from cli.cli_status_fmt import (Column, table, clip, limit, fmt_bytes, fmt_uptime, to_text, NONE_TXT,
                                LINE_WIDTH)

MAX_SHORT_LINES = 20
ARROWS = {'con': '<-->', 'setup': '<..>', 'out': '==>'}
LEFT_WIDTH = 19

# long form selectors (TNN: U L, U C, U H, U +)
SEL_L2, SEL_L4, SEL_HOST, SEL_ALL = 'L', 'C', 'H', '+'


def base_call(call: str) -> str:
    return str(call or '').upper().split('-')[0]


def _no_ssid0(call: str) -> str:
    """ TNN A U1: MD2ABC-0 is MD2ABC (like MH) """
    call = str(call or '').upper()
    return call[:-2] if call.endswith('-0') else call


def _calls(row) -> list:
    out = [row.get('up', '')]
    out += list(row.get('calls', ()) or ())
    for key in ('via', 'target'):
        text = str(row.get(key, '') or '')
        for part in text.replace('(', ' ').replace(')', ' ').replace('>', ' ').split():
            out.append(part.split(':')[-1])
            if ':' in part:
                out.append(part.split(':')[0])
    # TNN A U2: a port number in the downlink text ('1:MD2ABC', '(1)') is no call
    return [_no_ssid0(c) for c in out if c and not str(c).isdigit()]


def match_call(row, pattern: str) -> bool:
    """ Rufzeichen, Maske (* ?) or alias; without SSID every SSID matches. """
    raw = str(pattern or '').upper()
    pattern = _no_ssid0(raw)
    calls = _calls(row)
    if any(ch in pattern for ch in '*?'):
        return any(fnmatch.fnmatchcase(c, pattern) for c in calls)
    if '-' in raw:                  # with SSID (also -0, TNN A U1): exactly this one
        return pattern in calls
    return any(base_call(c) == pattern for c in calls)


def parse_args(args) -> dict:
    """ USER arguments -> {'sel': '' | L | C | H | +, 'port': int | None, 'call': str}.
        'U +' long form, 'U L/C/H' one table, 'U <port>', 'U <call|mask>', combinations allowed. """
    out = dict(sel='', port=None, call='')
    for arg in args or ():
        a = str(arg).strip().upper()
        if not a:
            continue
        if a in (SEL_L2, SEL_L4, SEL_HOST, SEL_ALL) and not out['sel']:
            out['sel'] = a
        elif a.isdigit() and out['port'] is None:
            out['port'] = int(a)
        elif not out['call']:
            out['call'] = a
    return out


def filter_rows(rows, sysop: bool, port=None, call: str = '') -> list:
    out = []
    for row in rows or ():
        if row.get('sysop_only') and not sysop:
            continue
        if port is not None and row.get('port') != port:
            continue
        if call and not match_call(row, call):
            continue
        out.append(row)
    return out


def _target(row, sysop: bool) -> str:
    if sysop and row.get('target_sysop'):
        return str(row['target_sysop'])
    return str(row.get('target', '') or '')


def _left(row) -> str:
    kind = row.get('kind', 'l2')
    up = str(row.get('up', '') or '')
    via = str(row.get('via', '') or '')
    if kind == 'l4':
        return 'Circuit({} {})'.format(via, up) if via else up
    if kind == 'host':
        return '{} {}'.format(via or 'Host', up).strip()
    return up


def short_line(row, sysop: bool) -> str:
    own = '>' if row.get('own') else ' '
    port = row.get('port')
    port_txt = str(port) if (port is not None and row.get('kind', 'l2') in ('l2', 'local')) else ''
    left = _left(row)
    arrow = ARROWS.get(row.get('state', 'con'), ARROWS['con'])
    target = _target(row, sysop)
    if len(left) > LEFT_WIDTH:
        line = '{}{:>2} {} {} {}'.format(own, port_txt, left, arrow, target)
    else:
        line = '{}{:>2} {:<{w}} {} {}'.format(own, port_txt, left, arrow, target, w=LEFT_WIDTH)
    line = line.rstrip()
    if len(line) > LINE_WIDTH:
        line = line[:LINE_WIDTH - 3] + '...'
    return line


def head_line(info: dict, count: int) -> str:
    """ 'MD1NOD POPTNO 2.127.25  up 3d04h  6 users' (info: call, alias, version, uptime) """
    info = info or {}
    parts = [str(info.get(k, '') or '') for k in ('call', 'alias', 'version')]
    text = ' '.join(p for p in parts if p)
    if info.get('uptime') is not None:
        text += '  up ' + fmt_uptime(info.get('uptime'))
    text += '  {} user{}'.format(count, '' if count == 1 else 's')
    return clip(text.strip())


def short_form(rows, info=None, sysop: bool = False, port=None, call: str = '',
               max_lines: int = MAX_SHORT_LINES) -> list:
    """ TNN 'USER': one line per connection, digipeated links left out. """
    rows = [r for r in filter_rows(rows, sysop, port, call) if not r.get('digi')]
    lines = [short_line(r, sysop) for r in rows]
    return [head_line(info, len(rows))] + limit(lines, max_lines, 'U +')


def _n(value) -> str:
    return NONE_TXT if value is None else str(value)


def _rtt(value) -> str:
    if value is None:
        return NONE_TXT
    value = float(value)
    return '{:.1f}s'.format(value) if value < 10 else '{}s'.format(int(value))


def _time(value) -> str:
    if value is None:
        return NONE_TXT
    value = int(value)
    if value < 3600:
        return '{}:{:02d}'.format(value // 60, value % 60)
    return fmt_uptime(value)


def _bytes(value) -> str:
    return NONE_TXT if value is None else fmt_bytes(value)


L2_COLS = [Column('L2 Po', 5, '>'), Column('Src', 9), Column('Dst', 9), Column('St', 3),
           Column('Rx', 2, '>'), Column('Tx', 2, '>'), Column('Re', 2, '>'), Column('RTT', 5, '>'),
           Column('RxB', 5, '>'), Column('TxB', 5, '>'), Column('Time', 5, '>')]
L4_COLS = [Column('L4 Node', 16), Column('User', 9), Column('St', 3), Column('Win', 3, '>'),
           Column('Rx', 2, '>'), Column('Tx', 2, '>'), Column('RTT', 5, '>'), Column('Time', 5, '>')]
LOCAL_COLS = [Column('Local Chain', 40), Column('Time', 5, '>')]
HOST_COLS = [Column('Host', 6), Column('Who', 9), Column('Where', 18), Column('Time', 5, '>'),
             Column('Address', 21, sysop_only=True)]


def _l2_row(r):
    return [str(_n(r.get('port'))), r.get('up', ''), r.get('dst', ''), r.get('st', ''), _n(r.get('rx')),
            _n(r.get('tx')), _n(r.get('re')), _rtt(r.get('rtt')), _bytes(r.get('rx_bytes')),
            _bytes(r.get('tx_bytes')), _time(r.get('time'))]


def _l4_row(r):
    return [r.get('via', ''), r.get('up', ''), r.get('st', ''), _n(r.get('win')), _n(r.get('rx')),
            _n(r.get('tx')), _rtt(r.get('rtt')), _time(r.get('time'))]


def _local_row(r, sysop):
    return ['{} > {}'.format(r.get('up', ''), _target(r, sysop)), _time(r.get('time'))]


def _host_row(r, sysop):
    return [r.get('via', '') or 'Host', r.get('up', ''), _target(r, sysop), _time(r.get('time')),
            r.get('host', '') if sysop else '']


def long_form(rows, info=None, sysop: bool = False, sel: str = SEL_ALL, port=None, call: str = '') -> list:
    """ TNN 'U +' / 'U L' / 'U C' / 'U H': tables; IP/AXIP only for the sysop. """
    rows = filter_rows(rows, sysop, port, call)
    lines = [head_line(info, len([r for r in rows if not r.get('digi')]))]
    sel = sel or SEL_ALL
    parts = []
    if sel in (SEL_L2, SEL_ALL):
        parts.append((L2_COLS, [_l2_row(r) for r in rows if r.get('kind', 'l2') == 'l2']))
    if sel in (SEL_L4, SEL_ALL):
        parts.append((L4_COLS, [_l4_row(r) for r in rows if r.get('kind') == 'l4']))
    if sel in (SEL_HOST, SEL_ALL):
        parts.append((LOCAL_COLS, [_local_row(r, sysop) for r in rows if r.get('kind') == 'local']))
        parts.append((HOST_COLS, [_host_row(r, sysop) for r in rows if r.get('kind') == 'host']))
    for cols, part in parts:
        if part:
            lines += table(cols, part, sysop=sysop)
    return [clip(line) for line in lines]


def user_list(rows, args=(), info=None, sysop: bool = False, short_only: bool = False) -> list:
    """ Whole USER output for the arguments (parse_args). short_only: BOX CLI (no long form). """
    a = parse_args(args)
    if a['sel'] and not short_only:
        return long_form(rows, info, sysop, a['sel'], a['port'], a['call'])
    return short_form(rows, info, sysop, a['port'], a['call'])


def db_lines(info: dict, dist_txt: str = '') -> list:
    """ Two lines User-DB short info (DEV-UserDB public_info, free list F7); empty fields left out:
        'MD1ABC  Max  Musterstadt  JO40AB 12km  Home MD1BBS.#XX.YYY.DEU.EU'
        '        Typ USER  SW PoPT-2.127  Seen 19.12. 20:14 P1' """
    if not info:
        return []
    call = str(info.get('call', '') or '')
    first = [call]
    for key in ('name', 'qth'):
        if info.get(key):
            first.append(str(info[key]))
    loc = str(info.get('loc', '') or '')
    if loc:
        first.append(loc + (' ' + dist_txt if dist_txt else ''))
    if info.get('home_bbs'):
        first.append('Home ' + str(info['home_bbs']))
    second = []
    if info.get('typ'):
        second.append('Typ ' + str(info['typ']))
    if info.get('software'):
        second.append('SW ' + str(info['software']))
    seen = info.get('last_seen')
    if seen:
        txt = 'Seen ' + time.strftime('%d.%m. %H:%M', time.localtime(float(seen)))
        if info.get('last_port') is not None:
            txt += ' P{}'.format(info['last_port'])
        second.append(txt)
    if info.get('http'):
        second.append(str(info['http']))
    lines = [clip('  '.join(first))]
    if second:
        lines.append(clip(' ' * (len(call) + 2) + '  '.join(second)))
    return lines


# sysop_info keys of the sysop line (DEV-UserDB R1): (key, label); AXIP never (readable over radio)
SYSOP_KEYS = (('rights_level', 'Rights'), ('connects', 'Conn'), ('last_conn', 'Last'), ('email', 'Mail'),
              ('sysop_call', 'Sysop'), ('alias', 'Alias'), ('telnet_access', 'Telnet'))


SYSOP_LINE_MAX = 79


def db_sysop_lines(info: dict) -> list:
    """ More lines for the sysop: 'BLOCKED  Rights admin  Conn 7  Last ...', 'Mail ...' (wrapped) """
    if not info:
        return []
    parts = ['BLOCKED'] if info.get('blocked') else []
    parts += ['{} {}'.format(label, info[key]) for key, label in SYSOP_KEYS if info.get(key) not in (None, '')]
    indent = ' ' * (len(str(info.get('call', '') or '')) + 2)
    lines, cur = [], ''
    for part in parts:                       # wrapped, not clipped: a long mail address stays whole
        if cur and len(indent + cur + '  ' + part) > SYSOP_LINE_MAX:
            lines.append(clip(indent + cur))
            cur = part
        else:
            cur = cur + '  ' + part if cur else part
    if cur:
        lines.append(clip(indent + cur))
    return lines
