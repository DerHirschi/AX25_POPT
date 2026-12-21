"""
Import of a TheNetNode start file (TNN179.TNB) into a routing config proposal (PRIO 9 L2).

The TNB is a list of ordinary node commands that TNN runs at start (l7host.c runbatch): ';' starts
a comment, '#' at the start of a line stands for ESC (host command). parse_tnb() reads the text and
returns a proposal: the routing config with the lines that belong to the router applied, plus one
report row per line. It changes nothing; the caller shows the proposal and the sysop decides
(apply via RoutingAdmin.apply_config). Tk-free, no file access.

Commands are matched like TNN (l7utils.c intern_command): the first name of the command table that
starts with the given word, so 'PAR', 'L4P' or 'BE' work as in the TNB.

Taken over (router):
  LINKS + TYP [P] port alias:call [digis] [INFO=text]   -> links (P = proxy: not in PoPT, noted)
  PARMS <nr|name> <value>                               -> params (TNN numbers, admin.PARMS_TAB);
                                                           Statusbake -> beacon.status_interval
  L4PARMS <nr|name> <value>                             -> params (admin.L4PARMS_TAB)
  BEACON <port> <min> 3 <dest>                          -> beacon.status_ports (STATUS beacon)
  PORT <port> ... L4AUTO=<0..4>                         -> auto.ports
  IPADDR <a.b.c.d>[/bits]                               -> ip.my_ip / ip.my_bits
  #I <call> <alias> (ESC I, host as local station)      -> local
Everything else is listed with the area that takes it over by hand (ports, text beacons, converse,
security, IP routes, AXIP). SYSPASS is never repeated in the report.

TNN port numbers are not PoPT port ids: port_map {tnn_port: popt_port_id} translates them; a port
without an entry keeps its number and is marked in the report.
"""
from __future__ import annotations

import copy
import re

from core.routing.admin import L4PARMS_TAB, PARMS_TAB, find_param
from core.routing.config import (BEACON_LIMITS, LINK_TYPES, getNew_routing_cfg, norm_alias, normalize_link,
                                 normalize_routing_cfg)
from core.routing.constants import PARAM_LIMITS

# TNN command table order (global.c cmdtab); only the names, for the abbreviation rule
COMMANDS = ('?', 'A', 'ALIAS', 'ARP', 'AXIPR', 'ATTACH', '//ECHO', 'BYE', 'BOX', 'BEACON', 'BUFFER', 'CONNECT',
            'C!', 'CLEAR', 'CONVERS', 'CQ', 'COPY', 'DEST', 'DATE', 'DETACH', 'DELETE', 'DIR', 'DOS', 'DCD',
            'DXCLUSTER', 'EDIT', 'ESC', 'GRAPH', 'HELP', 'HARDWARE', 'HTTPD', 'INFO', 'IPADDR', 'IPBCST',
            'IPCONVERS', 'IPROUTE', 'IRC', 'KERNELIF', 'KILL', 'LINKS', 'L3MHEARD', 'LOAD', 'L4PARMS', 'MAILBOX',
            'MHEARD', 'MONITOR', 'MYHOST', 'NODES', 'NEWS', 'PORT', 'PARMS', 'PACSAT', 'PADDLE', 'PING', 'PROMPT',
            'PROFIL', 'PROFILE', 'QUIT', 'ROUTES', 'READ', 'READBIN', 'RESET', 'RUNBATCH', 'STAT', 'SHELL',
            'SETSHELL', 'SPARAM', 'SPEECH', 'SYSOP', 'SYSPASS', 'START', 'SUSPEND', 'TALK', 'TEST', 'TELNET',
            'TIME')

# command -> (area, owner) for lines PoPT does not take over automatically
MANUAL = {
    'PORT': ('Port-Einstellungen', 'DEV-AX25'),
    'BEACON': ('Baken-Task', 'DEV-Scheduler'),
    'CONVERS': ('Converse', 'DEV-Converse'),
    'IPCONVERS': ('Converse', 'DEV-Converse'),
    'SUSPEND': ('Sicherheit', 'DEV-Security'),
    'KILL': ('Sicherheit', 'DEV-Security'),
    'SYSPASS': ('Sysop-Passwort', 'Sysop'),
    'ALIAS': ('CLI-Aliase', 'DEV-CLI'),
    'MAILBOX': ('CLI-Aliase', 'DEV-CLI'),
    'DXCLUSTER': ('CLI-Aliase', 'DEV-CLI'),
    'MYHOST': ('CLI-Aliase', 'DEV-CLI'),
    'PROMPT': ('Node-CLI', 'DEV-CLI'),
    'SPEECH': ('Node-CLI', 'DEV-CLI'),
    'MHEARD': ('MH-Einstellungen', 'DEV-Core'),
    'AXIPR': ('AXIP-Routen', 'DEV-AX25'),
    'IPROUTE': ('IP-Routen', 'DEV-NetRom (Routing-Fenster IP)'),
    'ARP': ('IP/ARP', 'DEV-NetRom (Routing-Fenster IP)'),
    'KERNELIF': ('IP/TUN', 'DEV-NetRom (Routing-Fenster IP)'),
    'HTTPD': ('nicht in PoPT', '-'),
    'PACSAT': ('nicht in PoPT', '-'),
}
# commands without lasting effect in a start file (display, connects, files)
NO_EFFECT = ('?', 'HELP', 'INFO', 'NODES', 'ROUTES', 'DEST', 'L3MHEARD', 'STAT', 'NEWS', 'DATE', 'TIME',
             'TALK', 'CQ', 'CONNECT', 'C!', 'BYE', 'QUIT', 'PING', 'GRAPH', 'BUFFER', 'DCD', 'MONITOR',
             'SPARAM', 'TEST', 'TELNET', 'PROFIL', 'PROFILE', 'SYSOP')

TAKEN, MANUAL_ROW, IGNORED, ERROR = 'taken', 'manual', 'ignored', 'error'
STATUSBAKE = (16, 'Statusbake')                          # TNN PARMS 16 (BEACON_STATUS build)
_IP_RE = re.compile(r'^(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?$')


def match_command(word: str) -> str:
    """intern_command(): the first table name that starts with the word ('' = unknown)."""
    word = str(word or '').upper()
    if not word:
        return ''
    for name in COMMANDS:
        if name.startswith(word):
            return name
    return ''


def _row(rows, num, text, status, target='', note=''):
    rows.append(dict(line=num, text=text, status=status, target=target, note=note))


def parse_tnb(text: str, base: dict | None = None, port_map: dict | None = None) -> dict:
    """-> {'routing': proposal (normalized), 'rows': [report row], 'counts': {status: n}}"""
    routing = normalize_routing_cfg(copy.deepcopy(base) if isinstance(base, dict) else getNew_routing_cfg())
    port_map = {int(k): int(v) for k, v in dict(port_map or {}).items()}
    rows = []
    for num, raw in enumerate(str(text or '').splitlines(), start=1):
        line = raw.split(';', 1)[0].strip()
        if not line:
            continue
        try:
            _line(routing, rows, num, line, port_map)
        except (ValueError, IndexError) as ex:
            shown = 'SYSPASS ****' if match_command(line.split()[0]) == 'SYSPASS' else line
            _row(rows, num, shown, ERROR, note=str(ex))
    routing = normalize_routing_cfg(routing)
    counts = {}
    for row in rows:
        counts[row['status']] = counts.get(row['status'], 0) + 1
    return dict(routing=routing, rows=rows, counts=counts)


def _port(port_map, value: str):
    tnn = int(value)
    if tnn in port_map:
        return port_map[tnn], ''
    return tnn, f'TNN-Port {tnn} ohne Zuordnung, Nummer übernommen'


def _line(routing, rows, num, line, port_map):
    if line.startswith('#'):                                     # ESC = host command
        words = line[1:].split()
        if words and words[0].upper() == 'I' and len(words) >= 2:
            call = words[1].upper()
            alias = norm_alias(words[2]) if len(words) > 2 else ''
            local = [e for e in routing['local'] if e.get('call') != call]
            local.append(dict(call=call, alias=alias, typ='L', hidden=alias.startswith('#'), enabled=True))
            routing['local'] = local
            _row(rows, num, line, TAKEN, 'local', 'Host als lokale Station; muss eine PoPT-Station sein')
        else:
            _row(rows, num, line, IGNORED, note='Host-Befehl ohne Bedeutung für PoPT')
        return
    words = line.split()
    cmd = match_command(words[0])
    args = words[1:]
    if cmd == 'LINKS':
        _links(routing, rows, num, line, args, port_map)
    elif cmd in ('PARMS', 'L4PARMS'):
        _parms(routing, rows, num, line, args, PARMS_TAB if cmd == 'PARMS' else L4PARMS_TAB)
    elif cmd == 'BEACON':
        _beacon(routing, rows, num, line, args, port_map)
    elif cmd == 'PORT':
        _port_line(routing, rows, num, line, args, port_map)
    elif cmd == 'IPADDR' and args:
        match = _IP_RE.match(args[0])
        if not match:
            raise ValueError(f'keine IP-Adresse: {args[0]}')
        routing['ip']['my_ip'] = match.group(1)
        if match.group(2):
            routing['ip']['my_bits'] = int(match.group(2))
        _row(rows, num, line, TAKEN, 'ip.my_ip')
    elif cmd in MANUAL:
        area, owner = MANUAL[cmd]
        shown = 'SYSPASS ****' if cmd == 'SYSPASS' else line
        _row(rows, num, shown, MANUAL_ROW, area, f'von Hand übernehmen ({owner})')
    elif cmd in NO_EFFECT:
        _row(rows, num, line, IGNORED, note='ohne bleibende Wirkung')
    else:
        _row(rows, num, line, IGNORED, note=f'unbekannt oder nicht übernommen ({cmd or words[0]})')


def _links(routing, rows, num, line, args, port_map):
    if len(args) < 3 or args[0] not in ('+', '-'):
        _row(rows, num, line, IGNORED, note='nur LINKS + / LINKS - werden ausgewertet')
        return
    mode, typ = args[0], args[1].upper()
    rest = args[2:]
    notes = []
    if rest and rest[0].upper() == 'P':
        notes.append('P (Proxy) gibt es in PoPT nicht')
        rest = rest[1:]
    if typ not in LINK_TYPES:
        raise ValueError(f'Linktyp {typ} unbekannt')
    port_id, note = _port(port_map, rest[0])
    if note:
        notes.append(note)
    rest = rest[1:]
    info = ''
    for i, word in enumerate(rest):
        if '=' in word:
            info = ' '.join(rest[i:]).split('=', 1)[1]
            rest = rest[:i]
            break
    ident = ' '.join(rest).replace(':', ' ').split()
    if not ident:
        raise ValueError('Rufzeichen fehlt')
    if len(ident) == 1:
        alias, call, digis = '', ident[0], []
    else:
        alias, call, digis = ident[0], ident[1], ident[2:]
    link = normalize_link(dict(call=call, alias=alias, typ=typ, port_id=port_id, digis=digis, info=info))
    if link is None:
        raise ValueError(f'Rufzeichen ungültig: {call}')
    links = [e for e in routing['links'] if (e.get('call'), e.get('port_id')) != (link['call'], port_id)]
    if mode == '+':
        links.append(link)
    routing['links'] = links
    _row(rows, num, line, TAKEN, 'links', '; '.join(notes))


def _parms(routing, rows, num, line, args, table):
    if len(args) < 2:
        _row(rows, num, line, IGNORED, note='nur Anzeige')
        return
    token, value = args[0], int(args[1])
    if table is PARMS_TAB and (token == str(STATUSBAKE[0]) or
                               (token.upper().startswith('ST') and STATUSBAKE[1].upper().startswith(token.upper()))):
        _default, low, high = BEACON_LIMITS['status_interval']
        routing['beacon']['status_interval'] = max(low, min(high, value))
        _row(rows, num, line, TAKEN, 'beacon.status_interval')
        return
    row = find_param(table, token)
    if row is None:
        _row(rows, num, line, IGNORED, note=f'Parameter {token} hat in PoPT kein Gegenstück')
        return
    key = row[2]
    low, high = PARAM_LIMITS.get(key, (0, 1 << 30))
    routing['params'][key] = max(low, min(high, value))
    note = '' if low <= value <= high else f'auf {routing["params"][key]} begrenzt'
    _row(rows, num, line, TAKEN, f'params.{key}', note)


def _beacon(routing, rows, num, line, args, port_map):
    # BEACON <port> <interval> <metric> <dest> [via] ; BEACON <port> = text
    if len(args) >= 4 and args[1].isdigit() and args[2].isdigit() and int(args[2]) == 3:
        port_id, note = _port(port_map, args[0])
        ports = set(routing['beacon']['status_ports'])
        ports.add(port_id)
        routing['beacon']['status_ports'] = sorted(ports)
        _row(rows, num, line, TAKEN, 'beacon.status_ports',
             '; '.join(n for n in ('STATUS-Bake; die Text-Bake dieses Ports von Hand (Baken-Task)', note) if n))
        return
    area, owner = MANUAL['BEACON']
    _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})')


def _port_line(routing, rows, num, line, args, port_map):
    auto = None
    for word in args[1:]:
        key, _, value = word.partition('=')
        if key.upper().startswith('L4A') and value.isdigit():
            auto = int(value)
    area, owner = MANUAL['PORT']
    if auto is None or not args or not args[0].isdigit():
        _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})')
        return
    port_id, note = _port(port_map, args[0])
    routing['auto'].setdefault('ports', {})[port_id] = auto
    _row(rows, num, line, TAKEN, 'auto.ports',
         '; '.join(n for n in (f'L4AUTO übernommen, übrige Port-Werte von Hand ({owner})', note) if n))


def report_text(result: dict) -> str:
    """Plain text of the report (for the console / a preview), one line per TNB line."""
    marks = {TAKEN: '+', MANUAL_ROW: '!', IGNORED: '-', ERROR: 'E'}
    lines = [f"{marks.get(r['status'], '?')} {r['line']:4d}  {r['text'][:60]:<60}  {r['target']}"
             + (f"  ({r['note']})" if r['note'] else '') for r in result['rows']]
    counts = ', '.join(f'{k} {v}' for k, v in sorted(result['counts'].items()))
    return '\n'.join(lines + ['', f'+ übernommen  ! von Hand  - ohne Wirkung  E Fehler   ({counts})'])


if __name__ == '__main__':          # preview only: python3 -m core.routing.tnb_import <file.tnb> [tnn=popt ...]
    import sys
    if len(sys.argv) < 2:
        sys.exit('usage: python3 -m core.routing.tnb_import <file.tnb> [tnn_port=popt_port ...]')
    with open(sys.argv[1], encoding='latin-1') as fh:
        _text = fh.read()
    _map = dict(tuple(int(x) for x in arg.split('=', 1)) for arg in sys.argv[2:])
    print(report_text(parse_tnb(_text, port_map=_map)))
