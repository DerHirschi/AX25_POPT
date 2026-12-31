"""
Import of a TheNetNode start file (TNB) into a routing config proposal (PRIO 9 L2).

The TNB is a list of ordinary node commands that TNN runs at start: ';' starts
a comment, '#' at the start of a line stands for ESC (host command). parse_tnb() reads the text and
returns a proposal: the routing config with the lines that belong to the router applied, plus one
report row per line. It changes nothing; the caller shows the proposal and the sysop decides
(apply via RoutingAdmin.apply_config). Tk-free, no file access.

Commands are matched like the TNN command line: the first name of the command table that
starts with the given word, so 'PAR', 'L4P' or 'BE' work as in the TNB.

Taken over (router):
  LINKS + TYP [P] port alias:call [digis] [INFO=text]   -> links (P = proxy: not in PoPT, noted)
  PARMS <nr|name> <value>                               -> params (TNN numbers, admin.PARMS_TAB);
                                                           Statusbake -> beacon.status_interval
  L4PARMS <nr|name> <value>                             -> params (admin.L4PARMS_TAB)
  BEACON <port> <min> 3 <dest>                          -> beacon.status_ports (STATUS beacon)
  BEACON <port> <min> 2 <dest>                          -> beacon.metric_ports (METRIC beacon) and the text
  BEACON <port> = <text>, BEACON <port> <min> 0..2 <dest> -> 'beacons': proposals for PoPT beacon tasks
                                                           (schedule/tnb_beacons.py, DEV-Scheduler)
  PORT <port> ... L4AUTO=<0..4>                         -> auto.ports
  IPADDR <a.b.c.d>[/bits]                               -> ip.my_ip / ip.my_bits
  #I <call> <alias> (ESC I, host as local station)      -> local
  ROUTES <call> QUAL=n CONSTATUS=n (TNN dump 'R ...')   -> route_quality / links.constatus
  AXIPR R + <call> <host> [U <udp>] (also ADD ... UDP)  -> links.axip_ip / axip_port of that call
CONV/CONVERS, IPCONV and PAR ConvSSID go to converse/tnb_conv.py (converse proposal, CONV station).
ROUTES and AXIPR are matched with the links after the whole file (the TNB may list them first).
Everything else is listed with the place in PoPT where it is taken over by hand (window -> field,
manual_list()); links on an AXIP port without a fixed address get a hint (TNN learns those
routes, PoPT learns them from heard frames, MH). SYSPASS is never repeated in the report.

TNN port numbers are not PoPT port ids: port_map {tnn_port: popt_port_id} translates them; a port
without an entry keeps its number and is marked in the report, a port mapped to None is skipped (its
lines are listed as ignored). tnn_ports() lists the ports of a start file for such a mapping,
sending_changes() what of a proposal would make PoPT transmit (for a confirmation before applying).
"""
from __future__ import annotations

import copy
import re
import sys

from core.routing.admin import L4PARMS_TAB, PARMS_TAB, find_param
from schedule import tnb_beacons
from core.routing.config import (BEACON_LIMITS, LINK_TYPES, ROUTE_QUALITY_RANGE, getNew_routing_cfg, norm_alias,
                                 normalize_link, normalize_routing_cfg)
from core.routing.constants import PARAM_LIMITS
from converse import tnb_conv

# TNN command table order; only the names, for the abbreviation rule
COMMANDS = ('?', 'A', 'ALIAS', 'ARP', 'AXIPR', 'ATTACH', '//ECHO', 'BYE', 'BOX', 'BEACON', 'BUFFER', 'CONNECT',
            'C!', 'CLEAR', 'CONVERS', 'CQ', 'COPY', 'DEST', 'DATE', 'DETACH', 'DELETE', 'DIR', 'DOS', 'DCD',
            'DXCLUSTER', 'EDIT', 'ESC', 'GRAPH', 'HELP', 'HARDWARE', 'HTTPD', 'INFO', 'IPADDR', 'IPBCST',
            'IPCONVERS', 'IPROUTE', 'IRC', 'KERNELIF', 'KILL', 'LINKS', 'L3MHEARD', 'LOAD', 'L4PARMS', 'MAILBOX',
            'MHEARD', 'MONITOR', 'MYHOST', 'NODES', 'NEWS', 'PORT', 'PARMS', 'PACSAT', 'PADDLE', 'PING', 'PROMPT',
            'PROFIL', 'PROFILE', 'QUIT', 'ROUTES', 'READ', 'READBIN', 'RESET', 'RUNBATCH', 'STAT', 'SHELL',
            'SETSHELL', 'SPARAM', 'SPEECH', 'SYSOP', 'SYSPASS', 'START', 'SUSPEND', 'TALK', 'TEST', 'TELNET',
            'TIME')

# command -> (area, owner, place in PoPT) for lines PoPT does not take over automatically
MANUAL = {
    'PORT': ('Port-Einstellungen', 'DEV-AX25', 'Einstellungen → Port → Port {port}'),
    'BEACON': ('Baken-Task', 'DEV-Scheduler', 'Einstellungen → Baken: neue Bake (Port, Intervall, Ziel, Text)'),
    'CONVERS': ('Converse', 'DEV-Converse', 'Einstellungen → Converse: Host-Name / Host-Links'),
    'IPCONVERS': ('Converse', 'DEV-Converse', 'Converse über TCP (IPCONV) gibt es in PoPT nicht: '
                                              'Host-Link über AX.25/NET/ROM (Einstellungen → Converse)'),
    'SUSPEND': ('Sicherheit', 'DEV-Security', 'Sperren: als Sysop an der Node-CLI neu eintragen'),
    'KILL': ('Sicherheit', 'DEV-Security', 'Sperren: als Sysop an der Node-CLI neu eintragen'),
    'SYSPASS': ('Sysop-Passwort', 'Sysop', 'Sysop-Passwort in PoPT neu vergeben (wird nicht übertragen)'),
    'ALIAS': ('CLI-Aliase', 'DEV-CLI', 'CLI-Aliase: Befehls-Alias anlegen'),
    'MAILBOX': ('CLI-Aliase', 'DEV-CLI', 'CLI-Aliase: Alias für den Connect zur Box (z. B. M)'),
    'DXCLUSTER': ('CLI-Aliase', 'DEV-CLI', 'CLI-Aliase: Alias für den Connect zum DX-Cluster'),
    'MYHOST': ('CLI-Aliase', 'DEV-CLI', 'CLI-Aliase: Alias für den Connect zum Sysop-Rechner'),
    'PROMPT': ('Node-CLI', 'DEV-CLI', 'Node-CLI: Prompt ist fest (Rufzeichen (Zeit)>)'),
    'SPEECH': ('Node-CLI', 'DEV-CLI', 'Node-CLI: Sprache mit LANG bzw. Einstellungen → Allgemein'),
    'MHEARD': ('MH-Einstellungen', 'DEV-Core', 'MH-Liste: Größe in den MH-Einstellungen'),
    'AXIPR': ('AXIP-Routen', 'DEV-AX25', 'Benutzer-DB → Eintrag {call} → AXIP-Adresse'),
    'IPROUTE': ('IP-Routen', 'DEV-NetRom (Routing-Fenster IP)', 'Routing-Fenster → IP → IP-Routen'),
    'ARP': ('IP/ARP', 'DEV-NetRom (Routing-Fenster IP)', 'Routing-Fenster → IP → ARP'),
    'KERNELIF': ('IP/TUN', 'DEV-NetRom (Routing-Fenster IP)', 'Routing-Fenster → IP → Kernel-Interface'),
    'HTTPD': ('nicht in PoPT', '-', 'nicht in PoPT (Web-Zugang: Einstellungen → Web)'),
    'PACSAT': ('nicht in PoPT', '-', 'nicht in PoPT'),
    'TELNET': ('Telnet-Port', 'DEV-AX25', 'Einstellungen → Port → neuer Port Typ TELNET'),
}
# TNN PORT keys (dump l7utils) -> PoPT port field; {v} = value, units noted where they differ
PORT_FIELDS = {
    'NAME': 'Port-Name (parm_PortName) = {v}',
    'MODE': 'Baud (parm_baud) = {v}',
    'TXD': 'KISS TX-Delay (parm_kiss_TXD) = {v} (10 ms wie TNN)',
    'TAIL': 'KISS Tail (parm_kiss_Tail) = {v}',
    'MAX': 'MaxFrame (parm_MaxFrame) = {v}',
    'PERS': 'KISS Persistenz (parm_kiss_Pers) = {v}',
    'SLOT': 'KISS Slottime (parm_kiss_Slot) = {v}',
    'T2': 'T2 (parm_T2) = {ms} ms (TNN: {v} × 10 ms)',
    'RETRY': 'N2 (parm_N2) = {v}',
    'PACLEN': 'PacLen (parm_PacLen) = {v}',
    'T3': 'T3 (parm_T3) = {v} s',
    'EAXMAXF': 'EAX-Fenster (parm_eax_maxframe) = {v}',
    'EAXMODE': 'EAX-Modus (parm_eax_mode): TNN-Modus {v}, in PoPT off/accept/try/only wählen',
    'IRTT': 'IRTT: PoPT rechnet T1 selbst (aus TXD und Baud), kein Feld',
    'DAMA': 'DAMA {v}: DAMA-Einstellungen des Ports',
    'CTEXT': 'C-Text {v}: Stationstexte je Port (Befehl TEXT)',
}
PORT_SKIP = ('MH', 'SYSOP', 'L4AUTO')        # MH always on in PoPT; SYSOP no field; L4AUTO taken over

# commands without lasting effect in a start file (display, connects, files)
NO_EFFECT = ('?', 'HELP', 'INFO', 'NODES', 'ROUTES', 'DEST', 'L3MHEARD', 'STAT', 'NEWS', 'DATE', 'TIME',
             'TALK', 'CQ', 'CONNECT', 'C!', 'BYE', 'QUIT', 'PING', 'GRAPH', 'BUFFER', 'DCD', 'MONITOR',
             'SPARAM', 'TEST', 'PROFIL', 'PROFILE', 'SYSOP')

TAKEN, MANUAL_ROW, IGNORED, ERROR = 'taken', 'manual', 'ignored', 'error'
STATUSBAKE = (16, 'Statusbake')                          # TNN PARMS 16, like TNN Statusbake
_IP_RE = re.compile(r'^(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?\Z')


def match_command(word: str) -> str:
    """intern_command(): the first table name that starts with the word ('' = unknown)."""
    word = str(word or '').upper()
    if not word:
        return ''
    for name in COMMANDS:
        if name.startswith(word):
            return name
    return ''


def _row(rows, num, text, status, target='', note='', where='', what=()):
    """where: place in PoPT (window -> field) for a line taken over by hand, what: the values there."""
    row = dict(line=num, text=text, status=status, target=target, note=note, where=where, what=list(what))
    rows.append(row)
    return row


def parse_tnb(text: str, base: dict | None = None, port_map: dict | None = None, node_call: str = '',
              base_converse: dict | None = None) -> dict:
    """-> {'routing': proposal (normalized), 'rows': [report row], 'counts': {status: n}, 'hints': [row],
    'converse': converse proposal, 'station': proposed CONV station or None (converse/tnb_conv.py),
    'beacons': [beacon task proposal] (schedule/tnb_beacons.finish, merge with tnb_beacons.merge_beacon_tasks)}"""
    routing = normalize_routing_cfg(copy.deepcopy(base) if isinstance(base, dict) else getNew_routing_cfg())
    port_map = {int(k): (None if v is None else int(v)) for k, v in dict(port_map or {}).items()}
    conv_map = {k: v for k, v in port_map.items() if v is not None}
    conv = tnb_conv.new_state(base_converse, node_call or routing.get('node_call', ''))
    beacons = tnb_beacons.new_state(node_call or routing.get('node_call', ''))
    rows, later = [], []
    for num, raw in enumerate(str(text or '').splitlines(), start=1):
        line = raw.split(';', 1)[0].strip()
        if not line:
            continue
        try:
            if line.startswith('#') or not tnb_conv.import_line(conv, rows, num, line, conv_map):
                _line(routing, rows, num, line, port_map, later, beacons)   # CONV/IPCONV/PAR ConvSSID: converse
        except _SkippedPort as ex:
            _row(rows, num, line, IGNORED, note=str(ex))
        except (ValueError, IndexError) as ex:
            shown = 'SYSPASS ****' if match_command(line.split()[0]) == 'SYSPASS' else line
            _row(rows, num, shown, ERROR, note=str(ex))
    for fnc, args in later:                     # ROUTES / AXIPR: after all LINKS lines
        fnc(routing, *args)
    hints = _axip_hints(routing, later)
    routing = normalize_routing_cfg(routing)
    counts = {}
    for row in rows:
        counts[row['status']] = counts.get(row['status'], 0) + 1
    converse = tnb_conv.finish(conv, [])
    return dict(routing=routing, rows=rows, counts=counts, hints=hints, converse=converse['converse'],
                station=converse['station'], beacons=tnb_beacons.finish(beacons))


class _SkippedPort(Exception):
    """port_map[tnn_port] is None: the line belongs to a port that is not taken over"""


def _port(port_map, value: str):
    tnn = int(value)
    if tnn in port_map:
        if port_map[tnn] is None:
            raise _SkippedPort(f'TNN-Port {tnn} wird nicht übernommen')
        return port_map[tnn], ''
    return tnn, f'TNN-Port {tnn} ohne Zuordnung, Nummer übernommen'


def _line(routing, rows, num, line, port_map, later, beacons=None):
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
        _beacon(routing, rows, num, line, args, port_map, beacons)
    elif cmd == 'PORT':
        _port_line(routing, rows, num, line, args, port_map)
    elif cmd == 'ROUTES':
        _routes(rows, num, line, args, later)
    elif cmd == 'AXIPR':
        _axipr(rows, num, line, args, later)
    elif cmd in ('TELNET', 'HTTPD', 'IPCONVERS'):
        _tcp_server(rows, num, line, cmd, args)
    elif cmd == 'IPADDR' and args:
        match = _IP_RE.match(args[0])
        if not match:
            raise ValueError(f'keine IP-Adresse: {args[0]}')
        routing['ip']['my_ip'] = match.group(1)
        if match.group(2):
            routing['ip']['my_bits'] = int(match.group(2))
        _row(rows, num, line, TAKEN, 'ip.my_ip')
    elif cmd in MANUAL:
        area, owner, where = MANUAL[cmd]
        shown = 'SYSPASS ****' if cmd == 'SYSPASS' else line
        _row(rows, num, shown, MANUAL_ROW, area, f'von Hand übernehmen ({owner})', where,
             () if cmd == 'SYSPASS' else (' '.join(args),))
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


def _beacon(routing, rows, num, line, args, port_map, beacons=None):
    # BEACON <port> <interval> <metric> <dest> [via] ; BEACON <port> = text
    if len(args) >= 4 and args[1].isdigit() and args[2].isdigit() and int(args[2]) == 3:
        port_id, note = _port(port_map, args[0])
        ports = set(routing['beacon']['status_ports'])
        ports.add(port_id)
        routing['beacon']['status_ports'] = sorted(ports)
        text_note = ('Text-Bake dieses Ports (TNN sendet beide): siehe Baken-Vorschläge' if beacons is not None else
                     'die Text-Bake dieses Ports von Hand (Baken-Task)')
        _row(rows, num, line, TAKEN, 'beacon.status_ports', '; '.join(n for n in ('STATUS-Bake', text_note, note) if n))
        if beacons is not None:
            tnb_beacons.note_status_port(beacons, num, args, port_id, note)
        return
    if not args:                                # BEACON alone lists the beacons (display only)
        _row(rows, num, line, IGNORED, note='ohne bleibende Wirkung')
        return
    metric = ''
    if len(args) >= 4 and args[1].isdigit() and args[2].isdigit() and int(args[2]) == 2:
        port_id, _note = _port(port_map, args[0])
        if port_id is not None:                 # METRIC beacon of this port (TNN sends the text beacon too)
            ports = set(routing['beacon'].get('metric_ports', []))
            ports.add(port_id)
            routing['beacon']['metric_ports'] = sorted(ports)
            metric = 'METRIC-Bake (beacon.metric_ports)'
    if beacons is not None:
        port_id, note = _port(port_map, args[0])
        status, target, row_note = tnb_beacons.import_line(beacons, num, line, args, port_id, note)
        _row(rows, num, line, status, target, '; '.join(n for n in (row_note, metric) if n))
        return
    if metric:
        _row(rows, num, line, TAKEN, 'beacon.metric_ports', f'{metric}; die Text-Bake dieses Ports von Hand '
                                                               f'(Baken-Task)')
        return
    if args and args[0].isdigit():
        _port(port_map, args[0])                                 # port mapped to None: skipped
    area, owner, where = MANUAL['BEACON']
    _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})', where, (' '.join(args),))


def _port_line(routing, rows, num, line, args, port_map):
    auto = None
    for word in args[1:]:
        key, _, value = word.partition('=')
        if key.upper().startswith('L4A') and value.isdigit():
            auto = int(value)
    area, owner, where = MANUAL['PORT']
    if not args or not args[0].isdigit():
        _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})', where.format(port='?'))
        return
    port_id, note = _port(port_map, args[0])
    what = _port_fields(args[1:])
    if auto is not None:
        routing['auto'].setdefault('ports', {})[port_id] = auto
        _row(rows, num, line, TAKEN, 'auto.ports',
             '; '.join(n for n in (f'L4AUTO übernommen, übrige Port-Werte von Hand ({owner})', note) if n),
             where.format(port=port_id) if what else '', what)
        return
    _row(rows, num, line, MANUAL_ROW, area, '; '.join(n for n in (f'von Hand übernehmen ({owner})', note) if n),
         where.format(port=port_id), what)


def _port_fields(words) -> list:
    """PORT key=value words -> what to enter in the PoPT port settings (one text per key)."""
    what = []
    for word in words:
        key, sep, value = word.partition('=')
        key = key.upper()
        if not sep or key in PORT_SKIP:
            continue
        value = value.strip()
        auto = value.endswith('a') and value[:-1].isdigit()
        number = value[:-1] if auto else value
        if key == 'MODE':
            digits = ''.join(ch for ch in number if ch.isdigit())
            number = digits or number
        if key == 'DAMA' and number.strip() in ('0', ''):
            continue
        text = PORT_FIELDS.get(key)
        if text is None:
            what.append(f'{key}={value}: ohne Gegenstück in PoPT')
            continue
        ms = int(number) * 10 if number.isdigit() else number
        entry = text.format(v=number, ms=ms)
        if auto and key != 'IRTT':
            entry += ' (TNN führt den Wert automatisch nach, PoPT: fester Wert' + \
                     (', MaxFrame automatisch einschalten)' if key == 'MAX' else ')')
        what.append(entry)
    return what


def _tcp_server(rows, num, line, cmd, args):
    """TELNET/HTTPD/IPCONV P <tcp port> | L <loglevel> (TNN DumpTCP)."""
    sub = args[0].upper() if args else ''
    if sub == 'P' and len(args) > 1 and args[1].isdigit():
        area, owner, where = MANUAL['TELNET' if cmd == 'TELNET' else cmd]
        what = (f'TCP-Port {args[1]} (parm_PortParm)',) if cmd == 'TELNET' else (f'TCP-Port {args[1]}',)
        _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})', where, what)
    elif sub == 'L':
        _row(rows, num, line, IGNORED, note='Log-Stufe des TNN-Servers; PoPT protokolliert im eigenen Log')
    elif cmd == 'IPCONVERS' and args:
        area, owner, where = MANUAL[cmd]
        _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})', where, (' '.join(args),))
    else:
        _row(rows, num, line, IGNORED, note='nur Anzeige')


def _assignments(args) -> dict:
    """'QUAL=40 CONSTATUS=1', 'Q 40 C 1' (TNN RoutesL4Para: first letter counts) -> {'Q': 40, 'C': 1}"""
    tokens = ' '.join(args).replace('=', ' ').split()
    values = {}
    for key, value in zip(tokens[::2], tokens[1::2]):
        if key[:1].upper() in ('Q', 'C') and value.isdigit():
            values[key[:1].upper()] = int(value)
    return values


def _routes(rows, num, line, args, later):
    values = _assignments(args[1:]) if args else {}
    if not values:
        _row(rows, num, line, IGNORED, note='nur Anzeige')
        return
    row = _row(rows, num, line, IGNORED)
    later.append((_apply_routes, (row, normalize_link(dict(call=args[0])) or {}, values)))


def _apply_routes(routing, row, link, values):
    call = link.get('call', '')
    links = [lk for lk in routing['links'] if lk.get('call') == call]
    if not links:
        row['note'] = f'Ziel {call or "?"} steht nicht in der Linkliste – bei TNN ebenfalls ohne Wirkung'
        return
    targets, notes = [], []
    if 'Q' in values:
        low, high = ROUTE_QUALITY_RANGE
        if low <= values['Q'] <= high:
            routing.setdefault('route_quality', {})[call] = values['Q']
            targets.append('route_quality')
        else:
            notes.append(f'QUAL {values["Q"]} außerhalb {low}–{high}, Min-Quality gilt')
    if values.get('C') in (0, 1):
        for lk in links:
            lk['constatus'] = bool(values['C'])
        targets.append('links.constatus')
    if any(lk.get('typ') != 'N-' for lk in links):
        notes.append('QUAL/CONSTATUS wirken nur bei Linktyp N- (TheNet)')
    row.update(status=TAKEN if targets else IGNORED, target=', '.join(targets), note='; '.join(notes))


def _axipr(rows, num, line, args, later):
    """AXIPR R + <call> <host> [U <udp>] | ADD <call> <host> [UDP <udp>] | U/MYUDP <port> | T/TIMEOUT <s> | ..."""
    words = [w.upper() for w in args]
    if words[:2] in (['R', '+'], ['ROUTE', '+']) or words[:1] == ['ADD']:
        rest = args[2:] if words[0] != 'ADD' else args[1:]
        if len(rest) < 2 or rest[0].upper() == 'DEFAULT':
            area, owner, _where = MANUAL['AXIPR']
            _row(rows, num, line, MANUAL_ROW, area, f'von Hand übernehmen ({owner})',
                 'AXIP-Default-Route gibt es in PoPT nicht: Adressen je Link eintragen', (' '.join(args),))
            return
        udp = 0
        if len(rest) >= 4 and rest[2].upper() in ('U', 'UDP') and rest[3].isdigit():
            udp = int(rest[3])
        row = _row(rows, num, line, IGNORED)
        later.append((_apply_axipr, (row, normalize_link(dict(call=rest[0])) or {}, rest[1], udp)))
    elif words[:1] in (['U'], ['MYUDP']) and len(args) > 1:
        _row(rows, num, line, MANUAL_ROW, 'AXIP-Port', 'von Hand übernehmen (DEV-AX25)',
             'Einstellungen → Port → AXIP-Port', (f'eigener UDP-Port {args[1]}',))
    elif words[:1] in (['T'], ['TIMEOUT']):
        _row(rows, num, line, IGNORED, note='Haltezeit gelernter AXIP-Routen; PoPT lernt die Adressen über '
                                            'die MH-Liste und behält sie')
    else:
        _row(rows, num, line, IGNORED, note='ohne bleibende Wirkung in PoPT')


def _apply_axipr(routing, row, link, host, udp):
    call = link.get('call', '')
    links = [lk for lk in routing['links'] if lk.get('call') == call]
    area, owner, where = MANUAL['AXIPR']
    if not udp:
        row.update(status=MANUAL_ROW, target=area, note=f'von Hand übernehmen ({owner})',
                   where='AXIP über IP-Protokoll (ohne UDP) gibt es in PoPT nicht', what=[f'{call} {host}'])
        return
    if not links:
        row.update(status=MANUAL_ROW, target=area, note=f'von Hand übernehmen ({owner}); kein Link mit {call}',
                   where=where.format(call=call), what=[f'{host} UDP {udp}'])
        return
    for lk in links:
        lk['axip_ip'], lk['axip_port'] = host, udp
    row.update(status=TAKEN, target='links.axip_ip/axip_port')


def _axip_hints(routing, later) -> list:
    """Links on a port that has fixed AXIP addresses, but none of their own: TNN reaches them over a
    learned (dynamic) route. -> one hint each for the hand list."""
    axip_ports = {lk.get('port_id') for lk in routing['links'] if lk.get('axip_ip')}
    hints = []
    for lk in routing['links']:
        if lk.get('port_id') in axip_ports and not lk.get('axip_ip') and lk.get('enabled', True):
            hints.append(dict(
                line=0, status=MANUAL_ROW, text=f"LINKS {lk.get('typ')} {lk.get('port_id')} {lk.get('call')}",
                target='links.axip_ip', note='AXIP-Adresse fehlt',
                where=f"Routing-Fenster → Links → {lk.get('call')} bearbeiten → AXIP-IP / UDP-Port",
                what=['in der TNB keine feste AXIP-Route (bei TNN gelernt). PoPT lernt die Adresse aus '
                      'empfangenen Frames (MH-Liste) und nutzt sie für den Link; bis sich der Nachbar einmal '
                      'gemeldet hat, ist er nicht erreichbar. Ist die Adresse bekannt: fest eintragen.']))
    return hints


def tnn_ports(text: str) -> list:
    """-> [(tnn_port, name)] sorted: every port of a start file (PORT lines with their NAME=, plus ports
    only used by LINKS / BEACON), name '' if the file names none. For the port mapping before parse_tnb()."""
    names = {}
    for raw in str(text or '').splitlines():
        words = raw.split(';', 1)[0].split()
        if len(words) < 2 or words[0].startswith('#'):
            continue
        cmd = match_command(words[0])
        if cmd == 'PORT' and words[1].isdigit():
            port = int(words[1])
            for word in words[2:]:
                key, sep, value = word.partition('=')
                if sep and key.upper() == 'NAME' and value:
                    names[port] = value
            names.setdefault(port, '')
        elif cmd == 'BEACON' and words[1].isdigit():
            names.setdefault(int(words[1]), '')
        elif cmd == 'LINKS' and len(words) >= 4 and words[1] in ('+', '-'):
            rest = words[3:]
            if rest and rest[0].upper() == 'P':
                rest = rest[1:]
            if rest and rest[0].isdigit():
                names.setdefault(int(rest[0]), '')
    return sorted(names.items())


def sending_changes(base: dict | None, proposal: dict, beacons: list | None = None,
                    beacon_tasks: list | None = None) -> list:
    """-> [(path, text)]: what of the routing proposal would make PoPT transmit that base does not
    (routing switched on, new or re-enabled links, status beacon ports, autorouting ports). Empty: applying
    sends nothing new. Texts German, for a confirmation in the wizard.
    beacons: parse_tnb()['beacons'] with the existing beacon tasks (DEV-Scheduler): text beacons that are on
    and new are listed too ('beacon_tasks')."""
    old = normalize_routing_cfg(copy.deepcopy(base) if isinstance(base, dict) else getNew_routing_cfg())
    new = normalize_routing_cfg(copy.deepcopy(proposal))
    found = []
    if new.get('enabled') and not old.get('enabled'):
        found.append(('enabled', 'Routing wird eingeschaltet (Rundsprüche an alle Nachbarn)'))
    old_links = {(lk['call'], lk['port_id']) for lk in old['links'] if lk.get('enabled', True)}
    for link in new['links']:
        if link.get('enabled', True) and (link['call'], link['port_id']) not in old_links:
            found.append(('links', f"Link {link['call']} auf Port {link['port_id']} (Typ {link['typ']}): "
                                   f"PoPT baut die Verbindung auf"))
    for port_id in sorted(set(new['beacon']['status_ports']) - set(old['beacon']['status_ports'])):
        found.append(('beacon.status_ports', f'STATUS-Bake auf Port {port_id}'))
    old_auto = old['auto'].get('ports', {})
    for port_id, value in sorted(new['auto'].get('ports', {}).items()):
        if value and not old_auto.get(port_id):
            found.append(('auto.ports', f'Autorouting (L4AUTO={value}) auf Port {port_id}'))
    if beacons:
        found.extend(tnb_beacons.sending_texts(beacons, beacon_tasks))
    return found


def manual_list(result: dict) -> list:
    """Everything to take over by hand: [(where, [(line, what), ...]), ...] in order of first appearance."""
    groups = {}
    for row in list(result.get('rows', [])) + list(result.get('hints', [])):
        if not row.get('where'):
            continue                            # also TAKEN rows with a rest by hand (PORT ... L4AUTO=)
        items = row.get('what') or [row['text']]
        groups.setdefault(row['where'], []).extend((row['line'], item) for item in items)
    return list(groups.items())


def report_text(result: dict) -> str:
    """Plain text of the report (for the console / a preview), one line per TNB line."""
    marks = {TAKEN: '+', MANUAL_ROW: '!', IGNORED: '-', ERROR: 'E'}
    lines = [f"{marks.get(r['status'], '?')} {r['line']:4d}  {r['text'][:60]:<60}  {r['target']}"
             + (f"  ({r['note']})" if r['note'] else '') for r in result['rows']]
    counts = ', '.join(f'{k} {v}' for k, v in sorted(result['counts'].items()))
    lines += ['', f'+ übernommen  ! von Hand  - ohne Wirkung  E Fehler   ({counts})']
    hand = manual_list(result)
    if hand:
        lines += ['', 'Bitte von Hand übernehmen (Ort in PoPT, Zeile der TNB, Wert):']
        for where, items in hand:
            lines.append(f'  {where}')
            lines += [f"    {f'Z. {num}' if num else '':>7}  {item}" for num, item in items]
    return '\n'.join(lines)


USAGE = 'usage: python3 -m core.routing.tnb_import <file.tnb> [tnn_port=popt_port|- ...]'


def cli_port_map(args) -> dict:
    """ 'tnn=popt' / 'tnn=-' arguments of the preview -> {tnn: popt | None}; ValueError with a plain message
        (GCV-92: '0=x' was a traceback) """
    port_map = {}
    for arg in args:
        tnn, sep, popt = str(arg).partition('=')
        if not sep or not tnn.strip().isdigit() or not (popt.strip() == '-' or popt.strip().isdigit()):
            raise ValueError(f"port assignment '{arg}': tnn_port=popt_port or tnn_port=- (numbers)")
        port_map[int(tnn)] = None if popt.strip() == '-' else int(popt)
    return port_map


def main(argv) -> int:
    """ preview only: the report of a TNB file; a missing / unreadable file or a wrong assignment is one line
        (GCV-92, blackbox E18.15), exit code 2 """
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        port_map = cli_port_map(argv[1:])
    except ValueError as err:
        print(f'tnb_import: {err}\n{USAGE}', file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding='latin-1') as fh:
            text = fh.read()
    except OSError as err:
        print(f"tnb_import: cannot read '{argv[0]}': {err.strerror or err}", file=sys.stderr)
        return 2
    print(report_text(parse_tnb(text, port_map=port_map)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
