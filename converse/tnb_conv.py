"""
Converse part of the TNB import (U2a): TheNetNode start file -> converse config proposal.

TNN writes its converse settings into the TNB (l7utils.c dump_convc, dump_parms):
  CONV HOSTNAME <name>                       -> converse.hostname
  CONV C <cname> <call> [<port> [via ...]]   -> converse.host_links: with a port 'l2' over that port
                                                (port_map like the routing import), without one 'l4'
                                                (TNN port 255 = over the NET/ROM net); cname is the
                                                partner's converse name (entry name and 'host')
  CONV C <cname> <hostname> [<port>]         -> TCP link of TNN: partner with mode 'tcp' (PRIO 56 S1),
                                                port default 3600; fallback and 'to radio' stay off
  PAR ConvSSID <n>                           -> own converse station <node call>-<n> (type CONV):
                                                station_call, host links dial from it like TNN
                                                (cvs_serv.c: upcall = myid with SSID convid);
                                                the station itself is only a proposal. TNN uses
                                                ConvSSID only for outgoing host links (no special
                                                handling of incoming connects to it), so does this.
  IPCONVERS ...                              -> TCP converse server for users: not in PoPT yet, by hand
parse_converse() reads the whole text, import_line() one line (for the routing import, which owns
the other lines). Nothing is changed: the caller shows the proposal and the sysop decides. The host
link master switch is never turned on (host links stay off until the sysop decides).
Tk-free, no file access.
"""
import copy
from typing import Optional

from cfg.converse_cfg import (MAX_HOST_LINKS, base_call, getNew_converse_cfg, normalize_converse_cfg,
                              normalize_host_link, normalize_hostname, normalize_station_call,
                              parse_tcp_target, tcp_target_text)

TAKEN, MANUAL_ROW, IGNORED, ERROR = 'taken', 'manual', 'ignored', 'error'     # as core/routing/tnb_import
CONV_SSID_PARAM = 'CONVSSID'
CONV_SSID_NUMBER = '11'          # TNN partab position of ConvSSID (global.c), before any #ifdef
TNN_NO_PORT = 255


# place in PoPT for what is left to the sysop (row 'where', as the routing import: window -> field)
WHERE_TCP = ('Converse-Nutzer über TCP (IPCONV) gibt es in PoPT noch nicht; Host-Links über TCP '
             'stehen unter Einstellungen → Converse')
WHERE_SWITCH = 'Einstellungen → Converse: Host-Links einschalten (nach Prüfung der Partner)'
WHERE_STATION = 'Einstellungen → Station: neue Station Typ CONV {call}, an die Ports hängen'
WHERE_TO_RADIO = 'Einstellungen → Converse: Partner {name}, Haken „darf auf Funk“ (Backbone)'
WHERE_PARTNER = 'Einstellungen → Converse: Partner von Hand anlegen (Port oder NET/ROM wählen)'


def _row(rows, num, text, status, target='', note='', where='', what=()):
    """where: place in PoPT for what the sysop still has to do, what: the values there"""
    rows.append(dict(line=num, text=text, status=status, target=target, note=note, where=where,
                     what=list(what)))


def _match(word: str, name: str, least: int) -> bool:
    """TNN abbreviation rule for the few words used here (CONV / CONVERS, IPCONV ..., C, HOSTNAME)"""
    word = str(word or '').upper()
    return len(word) >= least and name.startswith(word)


def new_state(base: Optional[dict] = None, node_call: str = '') -> dict:
    """Proposal being built: converse config (copy of base), proposed station, node call"""
    return dict(converse=normalize_converse_cfg(copy.deepcopy(base) if isinstance(base, dict)
                                                else getNew_converse_cfg()),
                station=None, node_call=base_call(node_call))


def is_converse_line(words) -> bool:
    """CONV/CONVERS, IPCONV/IPCONVERS, PAR/PARMS ConvSSID"""
    if not words:
        return False
    first = words[0].upper()
    if _match(first, 'CONVERS', 4) or _match(first, 'IPCONVERS', 3):
        return True
    if not (_match(first, 'PARMS', 2) and len(words) >= 2):        # 'P' alone is PORT in TNN
        return False
    token = words[1].upper()
    return token == CONV_SSID_NUMBER or (token.startswith('CONV') and CONV_SSID_PARAM.startswith(token))


def import_line(state: dict, rows: list, num: int, line: str, port_map: Optional[dict] = None) -> bool:
    """One TNB line (comment already removed). False if it is no converse line (row not written)."""
    words = line.split()
    if not is_converse_line(words):
        return False
    # None: the TNN port is not taken over (import wizard W17)
    port_map = {int(k): (None if v is None else int(v)) for k, v in dict(port_map or {}).items()}
    first = words[0].upper()
    try:
        if _match(first, 'IPCONVERS', 3):
            _row(rows, num, line, MANUAL_ROW, 'Converse (TCP)',
                 'IPCONV: Nutzer-Zugang über TCP hat PoPT noch nicht; von Hand entscheiden (DEV-Converse)',
                 WHERE_TCP, (' '.join(words[1:]) or 'IPCONV',))
        elif _match(first, 'PARMS', 2):
            _conv_ssid(state, rows, num, line, words[2:])
        elif len(words) >= 2 and _match(words[1], 'HOSTNAME', 1) and words[1].upper() != 'C':
            _hostname(state, rows, num, line, words[2:])
        elif len(words) >= 2 and words[1].upper() == 'C':
            _host_link(state, rows, num, line, words[2:], port_map)
        else:
            _row(rows, num, line, IGNORED, note='Converse-Befehl ohne bleibende Wirkung')
    except (ValueError, IndexError) as ex:
        _row(rows, num, line, ERROR, note=str(ex))
    return True


def _hostname(state, rows, num, line, args):
    if not args:
        raise ValueError('Hostname fehlt')
    name = normalize_hostname(args[0])
    if not name:
        raise ValueError(f'Hostname {args[0]} passt nicht (4 bis 9 Zeichen a-z 0-9 . -)')
    state['converse']['hostname'] = name
    _row(rows, num, line, TAKEN, 'converse.hostname')


def _host_link(state, rows, num, line, args, port_map):
    if len(args) < 2:
        raise ValueError('CONV C braucht Name und Rufzeichen')
    cname, target = args[0].lower(), args[1].upper()
    notes = []
    if '.' in target or not normalize_station_call(target):
        _tcp_link(state, rows, num, line, cname, args[1], args[2:])
        return
    rest = args[2:]
    if rest and int(rest[0]) != TNN_NO_PORT:
        tnn_port = int(rest[0])
        if tnn_port in port_map and port_map[tnn_port] is None:
            # its number could be another PoPT port: never guess, the sysop decides
            _row(rows, num, line, MANUAL_ROW, 'Converse (Partner)',
                 f'TNN-Port {tnn_port} wird nicht übernommen; Host-Link {cname} zu {target} von Hand anlegen',
                 WHERE_PARTNER, (' '.join(args),))
            return
        if tnn_port in port_map:
            port_id = port_map[tnn_port]
        else:
            port_id = tnn_port
            notes.append(f'TNN-Port {tnn_port} ohne Zuordnung, Nummer übernommen')
        link = dict(name=cname, host=cname, call=target, mode='l2', port_id=port_id, via=rest[1:])
    else:
        link = dict(name=cname, host=cname, call=target, mode='l4', port_id=-1, via=[])
        notes.append('über NET/ROM (L4)')
    link = normalize_host_link(link)
    if link is None:
        raise ValueError(f'Eintrag ungültig: {cname} {target}')
    _add_link(state, rows, num, line, link, notes)


def _tcp_link(state, rows, num, line, cname, addr, rest):
    """ CONV C <cname> <hostname> [<port>]: TCP partner (PRIO 56 S1) """
    if len(rest) > 1:
        raise ValueError('CONV C über TCP: nur Adresse und Port')
    target = parse_tcp_target(addr if not rest else f'{addr}:{rest[0]}')
    if target is None:
        _row(rows, num, line, MANUAL_ROW, 'Converse (TCP)',
             f'TCP-Link zu {addr}: Adresse oder Port nicht lesbar; von Hand anlegen',
             WHERE_PARTNER, (' '.join([cname, addr] + list(rest)),))
        return
    link = normalize_host_link(dict(name=cname, host=cname, call='', mode='tcp', addr=target[0],
                                    tcp_port=target[1], fallback='', to_radio=False))
    if link is None:
        raise ValueError(f'Eintrag ungültig: {cname} {addr}')
    _add_link(state, rows, num, line, link,
              [f'über TCP {tcp_target_text(*target)}; ohne "darf auf Funk" erreichen die Funk-Nutzer des '
               f'Partners deine Funk-Nutzer nicht'],
              where=WHERE_TO_RADIO.format(name=cname),
              what=(f'{cname}: "darf auf Funk" setzen, wenn er ein Backbone-Knoten mit lizenzierten '
                    f'Funk-Nutzern ist',))


def _add_link(state, rows, num, line, link, notes, where='', what=()):
    links = [e for e in state['converse']['host_links'] if e['name'] != link['name']]
    if len(links) >= MAX_HOST_LINKS:
        raise ValueError(f'mehr als {MAX_HOST_LINKS} Partner')
    links.append(link)
    state['converse']['host_links'] = links
    what = tuple(what)
    if not state['converse']['host_enabled']:
        notes.append('Host-Links bleiben aus, bis der Sysop sie einschaltet')
        what += (f"{link['name']} ({link['call'] or link.get('addr', '')}, {link['mode']})",)
        where = f'{where}; {WHERE_SWITCH}' if where else WHERE_SWITCH
    _row(rows, num, line, TAKEN, 'converse.host_links', '; '.join(notes), where, what)


def _conv_ssid(state, rows, num, line, args):
    if not args:
        _row(rows, num, line, IGNORED, note='nur Anzeige')
        return
    ssid = int(args[0])
    if not 0 <= ssid <= 15:
        raise ValueError(f'ConvSSID {ssid} außerhalb 0..15')
    state['converse']['host_ssid'] = ssid
    if ssid == 0:
        state['converse']['station_call'] = ''
        state['station'] = None
        _row(rows, num, line, TAKEN, 'converse.host_ssid', 'SSID 0: Host-Links wählen mit dem Node-Rufzeichen')
        return
    node = state.get('node_call', '')
    if not node:
        _row(rows, num, line, TAKEN, 'converse.host_ssid',
             f'Node-Rufzeichen unbekannt: Station <Node>-{ssid} mit Typ CONV von Hand anlegen '
             f'und im Tab Converse als Converse-Station wählen',
             WHERE_STATION.format(call=f'<Node>-{ssid}'),
             (f'danach Einstellungen → Converse: Converse-Station <Node>-{ssid}',))
        return
    call = f'{node}-{ssid}'
    state['converse']['station_call'] = call
    state['station'] = dict(call=call, stat_parm_cli='CONV')
    _row(rows, num, line, TAKEN, 'converse.station_call',
         f'Station {call} mit Typ CONV anlegen und an die Ports hängen (Stationsverwaltung): '
         f'TNN nutzt ConvSSID nur für ausgehende Host-Links; ohne die Station wählt PoPT nicht',
         WHERE_STATION.format(call=call), (f'Rufzeichen {call}, Typ CONV',))


def parse_converse(text: str, base: Optional[dict] = None, port_map: Optional[dict] = None,
                   node_call: str = '') -> dict:
    """-> {'converse': proposal (normalized), 'station': {'call', 'stat_parm_cli'} or None,
    'rows': [report row of the converse lines], 'counts': {status: n}}"""
    state = new_state(base, node_call)
    rows = []
    for num, raw in enumerate(str(text or '').splitlines(), start=1):
        line = raw.split(';', 1)[0].strip()
        if line and not line.startswith('#'):
            import_line(state, rows, num, line, port_map)
    return finish(state, rows)


def finish(state: dict, rows: list) -> dict:
    counts = {}
    for row in rows:
        counts[row['status']] = counts.get(row['status'], 0) + 1
    return dict(converse=normalize_converse_cfg(state['converse']), station=state['station'], rows=rows,
                counts=counts)
