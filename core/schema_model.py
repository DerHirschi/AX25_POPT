"""System schema 'PoPT overall system' (DEV-GUI SY1, GUI-35/37) - Tk-free view model.

In the core since P159 (KOORDINATION>WEB-49 F5, DEV-Web; cut agreed with DEV-GUI-2): the CLI command MAP SCHEMA
shows the same states as the schema window. gui/schema/model.py is this module under its old name (an alias in
sys.modules: imports and patches of the old name reach this module). Owner of the rules: DEV-GUI-2.

Sketch: DEV-GUI/berichte/SKIZZE_SYSTEMSCHEMA.md. One picture of the whole station like a control room:
radio ports on the left, the IP side on the right, the host in the middle with its stages (router, digi,
security, local interlink, BBS forward, CLI/node, APRS) and the lines between them.

Input is one plain dict per source (never live objects); a missing source (key absent or None) makes its
boxes 'nodata' - the schema shows "no data" instead of guessing (user N23). build_view() is pure: same
inputs, same view; rates come from the counters of the previous view.

inputs = {
  'ts': float,                                          # time of the collection
  'host': {'call': str, 'running': bool, 'uptime': s},
  'ports': [{'id', 'typ', 'name', 'running', 'rx_bytes', 'tx_bytes', 'digi': bool, 'digi_active': bool}],
  'conns': [row],      # rows like DEV-CLI cli_user_collect: kind l2|l4|host, up, dst, port, time, rx_bytes,
                       # tx_bytes, rtt, state; optional uid, path (list of node ids), digi, link, bbs
  'router': {'enabled', 'links_up', 'links', 'nodes', 'circuits',
             'locks': {'E', 'T', 'R', 'P'} counts or None},     # PRIO 10 (P10-4)
  'security': [line_states entry: service, port_id, level empty|half|full, alarm calm|busy|alert, sentence],
  'security_state': (text, 'ok'|'busy'|'off'|'down'),   # system_state() of DEV-Security, optional
  'local': {'stations': int, 'open': int},
  'digi': {'active': int, 'routes': [(from_port, to_port, src, dst)],   # digi_snapshot() of DEV-AX25, summed
           'l2_min': n, 'l2_active': bool, 'cfg_mode': 'L2'|'L3'|'L2+L3'|'',   # L2 digi (sources: frames tx)
           'ports': {port_id: {'mode', 'l2_min', 'l3', 'active'}}},
  'rx_echo': {'on': bool, 'rules': [(src_port, dst_port, calls tuple)]},  # PortManager.rx_echo (PRIO 31)
  'telnet': [{'call', 'since', 'rx', 'tx'}],
  'mcast': mcast_snapshot() dict (DEV-Multicast),
  'aprs': {'igate': 'off'|'connecting'|'up', 'rf_to_is': bool, 'is_to_rf': bool,   # I-Gate directions
           'beacon': 'ok'|'off', 'digi': bool, 'rx_per_min': n},                    # (proposed to DEV-APRS)
  'bbs': {'active', 'queued', 'held', 'last_error', 'rx_bytes', 'tx_bytes'},   # bytes: SY6, optional (DEV-BBS)
  'web': {'areas': {area: web.service status() entry: running, address, sessions, problem, tls, loopback,
                    proxy}, 'sys_available': bool},                                   # DEV-Web (SW1)
  'mail': bbs.mailsrv_state {'pop3'|'nntp'|'smtp': {running, problem, bind, port, clients, logged_in, tls}}, optional
                                                                                      # DEV-BBS (R63)
  'aprs_srv': aprs.srv_status {running, clients, exposure 'local'|'private'|'public'}, optional  # R63
  'converse': LocalConverse.host_status() + 'participants': n,                        # DEV-Converse (SC1)
              + optional 'users', 'remote', 'channels': n, 'partners': [{'name', 'call', 'state', 'locked',
              'reason', 'remote'}]                                     # PRIO 47 (sources.converse_details)
}
"""
from collections.abc import Mapping
from typing import Callable, Dict, List, Optional, Tuple

# states of boxes and lines; each one has a mark, so colour is never the only signal
OK, ACTIVE, WARN, FAULT, OFF, NODATA = 'ok', 'active', 'warn', 'fault', 'off', 'nodata'
STATE_MARK = {OK: '', ACTIVE: '', WARN: '⚠', FAULT: '✖', OFF: '', NODATA: '?'}

RADIO_TYPES = ('KISSSER', 'KISSTCP', 'AX25KERNEL', 'AGWPE-TCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
IP_TYPES    = ('AXIP', 'TELNET')
# Security line of a port: taken from line_states (= register_service of the port, with its proto). Only when
# DEV-Security gives no data, this table by port type draws the line with a '?' circle (GUI-48).
SECURED_TYPES = {'AXIP': ('axip', 'UDP'), 'TELNET': ('telnet', 'TCP'), 'TNC-EMU-TCP-SRV': ('tnc_emu', 'TCP')}
OUTGOING_TYPES = ('KISSTCP', 'TNC-EMU-TCP-CL', 'AGWPE-TCP')    # TCP clients: no security line, 'outgoing'
RADIO_SERVICE = 'ax25'
APRS_SRV_SERVICE = 'aprs_srv'        # the built-in APRS server for clients (ax25aprs/aprs_server.py)
OWN_BOX_SERVICES = ('ax25', 'mcast', APRS_SRV_SERVICE)                             # lines that are not a port's transport line
WEB_LINE = 'web'                    # the one web -> security line; its level is the weaker of these services
WEB_SERVICES = {'bbs': 'web_bbs', 'sys': 'web_sys'}             # web/security_hook.py SERVICES (DEV-Web)
MAIL_LINE = 'mail'                  # the one mail -> security line; its level is the weaker of the running servers
# bbs.mailsrv_state (DEV-BBS, bbs/mail_server/manager.SERVERS); the security services have the same names.
# R73 (user, 2.127.91): SMTP (since R70) was missing in the box - a test keeps this equal to the BBS's list
MAIL_SERVERS = ('pop3', 'nntp', 'smtp')
RGUI_SLOT = (3, 0)                  # PRIO 133 b (user): the remote GUI box at the top, above SECURITY
RGUI_SERVICE = 'gui'                # its security line: line_states of the service 'gui' (core/security/lines.py)
SEC_ORDER = ('empty', 'half', 'full')
CONV_CONNECTING_WARN_S = 60     # a host link that dials longer than this turns the converse box yellow
# fixed stages; slot = (column, row) in the grid of the drawing layer (columns: 0 radio ... 4 IP side)
STAGES = {
    'host':     (2, 2),
    'router':   (2, 1),
    'digi':     (1, 0),
    'rx_echo':  (1, 1),         # PRIO 31: beside the digi, its own lines from source to target port
    'security': (3, 1),
    'local':    (3, 3),
    'bbs':      (1, 4),
    'cli':      (2, 4),
    'aprs':     (3, 4),
    'converse': (3, 2),         # SC1: right of the host (DEV-Converse host links); (1,3) shared a line end (GUI-61)
}
RATE_HIGH = 1000.0      # B/s: from here a line is drawn thick
MAX_SIDE_PORTS = 6      # boxes per side; more are folded into one "+n" box
# PRIO 133 (user): the services of the IP column, one box each, in this fixed order (nothing jumps). Rows of the
# column: the IP ports, then the services; when they do not fit into MAX_IP_ROWS, the disturbed and active ones
# are shown first and the quiet ones are folded into one "+n" box (as the ports from the 7th on); a click on it
# lists them. ftp/prp/fs: places for the parts of their owners (schema.state 'ftp', 'prp', 'fs'), drawn once there
SERVICE_ORDER = ('web', 'mcast', 'aprsis', 'mail', 'ftp', 'ip_srv', 'mqtt', 'prp', 'fs')
MAX_IP_ROWS = 9         # rows of the IP column as before (6 ports + 3 services, R63)
SERVICE_ROWS_MIN = 3    # the services keep at least these rows (web, mcast, aprsis before PRIO 133)
SVC_MORE = 'more:svc'


class SchemaNode:
    __slots__ = ('id', 'kind', 'title', 'lines', 'state', 'slot', 'side', 'notes')

    def __init__(self, node_id: str, kind: str, title: str, slot: Tuple[int, int], side: str = ''):
        self.id, self.kind, self.title, self.slot, self.side = node_id, kind, title, slot, side
        self.lines: List[str] = []
        self.notes: List[str] = []      # only in the detail panel (click on the box), not in the box
        self.state = OK

    def __repr__(self):
        return f'SchemaNode({self.id}, {self.state})'


class SchemaEdge:
    __slots__ = ('a', 'b', 'proto', 'state', 'rate', 'sec_level', 'sec_alarm', 'sec_text', 'sec_service', 'arrow',
                 'label_dx')

    def __init__(self, a: str, b: str, proto: str = '', state: str = OK):
        self.a, self.b, self.proto, self.state = a, b, proto, state
        self.rate = 0.0                     # B/s rx + tx on this line
        self.sec_level: Optional[str] = None  # empty|half|full; None = no security line here
        self.sec_alarm = ''                 # calm|busy|alert
        self.sec_text = ''
        self.sec_service = ''               # service of line_states (click: events of this service)
        self.arrow = 'both'                 # both|first (towards a)|last (towards b)|none: direction of the data
        self.label_dx = 0                   # protocol label: characters further right (inner lines)

    @property
    def key(self) -> Tuple[str, str]:
        return self.a, self.b

    @property
    def width(self) -> int:
        """1 idle, 2 traffic, 3 much traffic (thickness also tells the amount without colour)"""
        if self.rate >= RATE_HIGH:
            return 3
        return 2 if self.rate > 0 else 1


class SchemaConn:
    __slots__ = ('uid', 'call', 'port', 'kind', 'path', 'since', 'rx', 'tx', 'rtt', 'warnings')

    def __init__(self, row: dict, path: List[str], warnings: List[str]):
        self.uid = str(row.get('uid') or f"{row.get('kind', '')}:{row.get('port', '')}:{row.get('dst', '')}")
        self.call = str(row.get('dst', ''))
        self.port = row.get('port')
        self.kind = str(row.get('kind', ''))
        self.path = path
        self.since = row.get('time')
        self.rx, self.tx, self.rtt = row.get('rx_bytes'), row.get('tx_bytes'), row.get('rtt')
        self.warnings = warnings


class SchemaView:
    def __init__(self, ts: float):
        self.ts = ts
        self.nodes: Dict[str, SchemaNode] = {}
        self.edges: List[SchemaEdge] = []
        self.conns: List[SchemaConn] = []
        self.header = {'rate_rx': None, 'rate_tx': None, 'conns': None, 'warnings': 0}
        self.sources: Dict[str, str] = {}           # source: ok|none
        self.counters: Dict[str, Tuple[int, int]] = {}  # node id: (rx_bytes, tx_bytes) for the next rates
        self.rates: Dict[str, Tuple[float, float]] = {}
        self.web_services: List[str] = []           # security services of the running web areas (SW1)
        self.mail_services: List[str] = []          # security services of the running mail servers (R63)
        self.conn_rates: Dict[str, float] = {}      # conn uid: B/s rx + tx in the last period (R49)
        self.pkts: Dict[str, Tuple[int, int]] = {}  # node id: (rx_pkts, tx_pkts), MCast (R49)
        self.pkt_rates: Dict[str, float] = {}       # node id: packets/s rx + tx in the last period

    def edge(self, a: str, b: str) -> Optional[SchemaEdge]:
        for e in self.edges:
            if (e.a, e.b) in ((a, b), (b, a)):
                return e
        return None

    def path_edges(self, path: List[str]) -> List[SchemaEdge]:
        out = []
        for a, b in zip(path, path[1:]):
            e = self.edge(a, b)
            if e is not None:
                out.append(e)
        return out

    def signature(self) -> tuple:
        """Changes only when the drawing must be rebuilt (boxes, lines, states) - not for numbers."""
        return (tuple(sorted((n.id, n.state, n.slot) for n in self.nodes.values())),
                tuple(sorted((e.a, e.b, e.state, e.width, e.sec_level or '', e.sec_alarm, e.arrow)
                             for e in self.edges)))


# ------------------------------------------------------------------ formatting
NBSP = '\u00a0'      # keeps a number and its unit on one line when a label wraps


def decimal_sep(tr: Callable[[str], str]) -> str:
    """Decimal separator of the GUI language (string 'sy_decimal'); '.' if the table has none."""
    sep = tr('sy_decimal')
    return sep if isinstance(sep, str) and len(sep) == 1 else '.'


def _as_int(value, default: int = 0) -> int:
    """Number from a source field; None or garbage gives the default instead of an exception."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def fmt_bytes(n, dec: str = '.') -> str:
    if not isinstance(n, (int, float)):
        return '–'
    if n < 1000:
        return f'{n:.0f}{NBSP}B'
    if n < 1000000:
        return f'{n / 1000:.1f}'.replace('.', dec) + f'{NBSP}kB'
    return f'{n / 1000000:.1f}'.replace('.', dec) + f'{NBSP}MB'


def fmt_rate(bps: Optional[float], dec: str = '.') -> str:
    if bps is None:
        return '–'
    if bps < 1000:
        return f'{bps:.0f}{NBSP}B/s'
    return f'{bps / 1000:.1f}'.replace('.', dec) + f'{NBSP}kB/s'


def _rate(prev: Optional['SchemaView'], node_id: str, rx, tx, ts: float) -> Tuple[Optional[float], Optional[float]]:
    if not isinstance(rx, int) or not isinstance(tx, int) or prev is None:
        return None, None
    old = prev.counters.get(node_id)
    dt = ts - prev.ts
    if dt <= 0 and old == (rx, tx):         # same source snapshot again: keep the last rate (STATISTIK>GUI-12)
        return prev.rates.get(node_id, (None, None))
    if old is None or dt <= 0 or rx < old[0] or tx < old[1]:        # restart of a counter: no rate this tick
        return None, None
    return (rx - old[0]) / dt, (tx - old[1]) / dt


# ------------------------------------------------------------------ build
def port_side(typ: str) -> str:
    return 'ip' if typ in IP_TYPES else 'radio'


# R78 (KOORDINATION>GUI-2-98): a part of schema.state a remote GUI gets masked (leaks.redact_result puts '***' for a
# key like host / ip_*, PRIO 137) looks the same in every box: there, state unknown, 'hidden' - never an empty box
# here and no box there. The sections get None for it (none reads a '***'); the boxes that exist only with data
# (MASKED_BOXES) are made for it. Locally nothing is masked - the same rule holds there.
MASKED = '***'
MASKED_BOXES = {'mqtt': 'MQTT', 'ip_srv': 'sy_ip_srv', 'ftp': 'FTP', 'prp': 'PRP', 'fs': 'FS/PACSAT',
                'mail': 'MAIL', 'web': 'WEB', 'mcast': 'MCAST'}


def masked_parts(inputs: dict) -> set:
    return {k for k, v in inputs.items() if isinstance(v, str) and v == MASKED}


def _show_masked(node: SchemaNode, tr):
    node.state, node.lines = NODATA, [tr('sy_masked')]
    node.notes = [n for n in node.notes if n != tr('sy_masked_hint')] + [tr('sy_masked_hint')]


def _masked_boxes(view: SchemaView, masked: set, tr):
    """ before place_services: the service box of a masked part, where the section made none """
    for sid, title in MASKED_BOXES.items():
        if sid in masked and sid not in view.nodes:
            view.nodes[sid] = SchemaNode(sid, 'service', tr(title) if title.startswith('sy_') else title, (4, 0), 'ip')


def _mark_masked(view: SchemaView, masked: set, tr):
    for sid in masked:
        node = view.nodes.get(sid)
        if node is not None:
            _show_masked(node, tr)
    if 'ports' in masked:
        for sid in ('none:radio', 'none:ip'):
            if sid in view.nodes:
                _show_masked(view.nodes[sid], tr)


def build_view(inputs: dict, prev: Optional[SchemaView] = None, tr: Callable[[str], str] = lambda k: k) -> SchemaView:
    masked = masked_parts(inputs)
    if masked:
        inputs = {k: (None if k in masked else v) for k, v in inputs.items()}
    ts = float(inputs.get('ts') or 0.0)
    view = SchemaView(ts)
    for src in ('host', 'ports', 'conns', 'router', 'security', 'local', 'digi', 'rx_echo', 'telnet', 'mcast',
                'aprs', 'bbs', 'web', 'converse'):
        view.sources[src] = 'masked' if src in masked else 'none' if inputs.get(src) is None else 'ok'

    # ---- stages
    for sid, slot in STAGES.items():
        view.nodes[sid] = SchemaNode(sid, 'host' if sid == 'host' else 'stage', tr(f'sy_{sid}'), slot)
    _host(view, inputs.get('host'), tr)
    _router(view.nodes['router'], inputs.get('router'), tr)
    _local(view.nodes['local'], inputs.get('local'), tr)
    _digi(view.nodes['digi'], inputs.get('digi'), tr)
    _rx_echo(view.nodes['rx_echo'], inputs.get('rx_echo'), tr)
    _bbs(view.nodes['bbs'], inputs.get('bbs'), tr, view, prev)
    _aprs(view.nodes['aprs'], inputs.get('aprs'), tr)
    _converse(view.nodes['converse'], inputs.get('converse'), ts, tr)

    # ---- ports
    ports = inputs.get('ports')
    radio, ip = [], []
    for p in ports or []:
        (ip if port_side(str(p.get('typ', ''))) == 'ip' else radio).append(p)
    # R63: a MAIL box takes one port row of the IP side, so the rows stay as without it (host-router line)
    side_max = {'radio': MAX_SIDE_PORTS, 'ip': MAX_SIDE_PORTS - (1 if mail_running(inputs.get('mail')) else 0)}
    for side, plist, col in (('radio', radio, 0), ('ip', ip, 4)):
        most = side_max[side]
        shown = plist if len(plist) <= most else plist[:most - 1]
        for row, p in enumerate(shown):
            _port(view, p, (col, row), side, prev, tr)
        if len(shown) < len(plist):
            more = SchemaNode(f'more:{side}', 'more', f'+{len(plist) - len(shown)}', (col, most - 1), side)
            more.lines = [', '.join(str(p.get('id')) for p in plist[len(shown):])]
            view.nodes[more.id] = more
    if ports is None:
        for side, col in (('radio', 0), ('ip', 4)):
            node = SchemaNode(f'none:{side}', 'port', tr('sy_ports'), (col, 0), side)
            node.state, node.lines = NODATA, [tr('sy_no_data')]
            view.nodes[node.id] = node
    elif not radio:        # known, but no radio port configured: say so (the IP side has MCast/APRS-IS boxes)
        node = SchemaNode('none:radio', 'port', tr('sy_ports'), (0, 0), 'radio')
        node.state, node.lines = OFF, [tr('sy_no_ports')]
        view.nodes[node.id] = node
    # services on the IP side without an own port box
    # R48: without port data the 'no data' box holds row 0 of the IP side (web lay on top of it)
    ip_row = 1 if ports is None else min(len(ip), side_max['ip'])
    _web(view, inputs.get('web'), (4, ip_row), tr, inputs.get('converse'))
    _mcast(view, inputs.get('mcast'), (4, ip_row + 1), prev, tr)
    _aprsis(view, inputs.get('aprs'), (4, ip_row + 2), tr, inputs.get('aprs_srv'))
    _mail(view, inputs.get('mail'), (4, ip_row + 3), tr)
    _mqtt(view, inputs.get('mqtt'), tr)
    _ip_srv(view, inputs.get('ip_srv'), tr)
    for sid, title in (('ftp', 'FTP'), ('prp', 'PRP'), ('fs', 'FS/PACSAT')):
        _plain_service(view, sid, title, inputs.get(sid), tr)
    _masked_boxes(view, masked, tr)
    _mark_masked(view, masked, tr)
    place_services(view, ip_row, tr)
    _rgui(view, inputs.get('web'), tr, inputs.get('security_state'))

    # ---- lines
    port_of = {f"port:{p.get('id')}": p for p in ports or []}
    sec_lines = inputs.get('security')
    for node in list(view.nodes.values()):
        if node.kind == 'port':
            p = port_of.get(node.id)
            if node.side == 'radio':
                edge = SchemaEdge(node.id, 'host', 'AX.25')
                edge.sec_service = RADIO_SERVICE
                view.edges.append(edge)
            if p is not None:
                sec = security_line_of(p, sec_lines)
                node.notes.append(security_note(p, sec, sec_lines, tr))
                if sec is not None:
                    edge = SchemaEdge(node.id, 'security', sec[1])
                    edge.sec_service = sec[0]
                    view.edges.append(edge)
        elif node.id == 'web':
            edge = SchemaEdge('web', 'security', 'TCP')
            edge.sec_service = WEB_LINE
            view.edges.append(edge)
        elif node.id == 'mail':
            edge = SchemaEdge('mail', 'security', 'TCP')
            edge.sec_service = MAIL_LINE
            view.edges.append(edge)
        elif node.id == 'rgui':           # PRIO 133 b: always there, dashed while the listener is off
            edge = SchemaEdge('rgui', 'security', 'TCP')
            edge.sec_service = RGUI_SERVICE
            view.edges.append(edge)
        elif node.id in SERVICE_LINES:    # PRIO 133: a security line of its own (one line_states entry)
            edge = SchemaEdge(node.id, 'security', 'TCP')
            edge.sec_service = SERVICE_LINES[node.id]
            view.edges.append(edge)
        elif node.id == 'mcast':
            edge = SchemaEdge('mcast', 'security', 'UDP')
            edge.sec_service = 'mcast'
            view.edges.append(edge)
        elif node.id == 'aprsis':
            edge = SchemaEdge('aprsis', 'aprs', 'TCP')
            edge.arrow = igate_arrow(inputs.get('aprs'))
            view.edges.append(edge)
            if aprs_srv_running(inputs.get('aprs_srv')):     # R63: the APRS server's line to security
                edge = SchemaEdge('aprsis', 'security', 'TCP')
                edge.sec_service = APRS_SRV_SERVICE
                view.edges.append(edge)
    digi_on = not digi_off(inputs.get('digi'))
    for p in ports or []:           # a digi connects ports only: no line to the host, none while it is off
        if digi_on and p.get('digi') and f"port:{p.get('id')}" in view.nodes:
            view.edges.append(SchemaEdge(f"port:{p.get('id')}", 'digi', 'AX.25'))
    view.edges += rx_echo_edges(inputs.get('rx_echo'), view.nodes)
    for a, b, proto in (('security', 'host', ''), ('router', 'host', 'L3/L4'),
                        ('host', 'local', 'LL'), ('host', 'bbs', 'FWD'), ('host', 'cli', ''), ('host', 'aprs', ''),
                        ('host', 'converse', '')):
        view.edges.append(SchemaEdge(a, b, proto))
    view.edge('host', 'local').label_dx = 1        # R37 user: 'LL' under CONVERSE one character off the line
    for e in view.edges:
        e.state = _edge_state(view.nodes.get(e.a), view.nodes.get(e.b))
        e.rate = sum(view.rates.get(e.a, (0.0, 0.0)))     # outer lines: rate of their port
    for p in ports or []:           # the line port-digi is lit only with digi traffic of that port (L2 or L3)
        e = view.edge(f"port:{p.get('id')}", 'digi')
        if e is not None and 'digi_active' in p:
            if p['digi_active'] and e.state == OK:
                e.state = ACTIVE
            elif not p['digi_active'] and e.state == ACTIVE:
                e.state = OK

    _security(view, inputs.get('security'), ports or [], tr, inputs.get('security_state'))
    _conns(view, inputs.get('conns'), ports or [], tr)
    _traffic(view, prev)
    _header(view)
    return view


def _host(view: SchemaView, host: Optional[dict], tr):
    node = view.nodes['host']
    if not isinstance(host, dict):      # None; masked ('***', PRIO 137): build_view shows it as hidden (R78)
        node.state, node.lines = NODATA, [tr('sy_no_data')]
        return
    call = str(host.get('call', ''))
    node.title = f"{tr('sy_host')}  {call}".strip()
    node.state = OK if host.get('running', True) else FAULT
    up = host.get('uptime')
    node.lines = [tr('sy_running') if host.get('running', True) else tr('sy_stopped')]
    if isinstance(up, (int, float)):
        node.lines.append(f"{tr('sy_uptime')} {int(up // 86400)}{NBSP}d {int(up % 86400 // 3600)}{NBSP}h")


def _nodata(node: SchemaNode, data, tr) -> bool:
    if data is None:
        node.state, node.lines = NODATA, [tr('sy_no_data')]
        return True
    return False


def _router(node: SchemaNode, r: Optional[dict], tr):
    if _nodata(node, r, tr):
        return
    if not r.get('enabled'):
        node.state, node.lines = OFF, [tr('sy_off')]
        return
    up, links = _as_int(r.get('links_up')), _as_int(r.get('links'))
    node.lines = [f"{tr('sy_links')} {up}/{links}", f"{tr('sy_nodes')} {r.get('nodes', 0)}",
                  f"{tr('sy_circuits')} {r.get('circuits', 0)}"]
    locks = lock_line(r.get('locks'))
    if locks:                       # PRIO 10 (P10-4): 'Sperren E2 T1 R3'; double-click -> routing window
        node.lines.append(f"{tr('sy_locks')} {locks}")
        node.notes.append(tr('sy_locks_hint'))
    node.state = WARN if links and up < links else (ACTIVE if r.get('circuits') else OK)


LOCK_ORDER = ('E', 'T', 'R', 'P')


def lock_line(counts) -> str:
    """'E2 T1 R3' - only kinds with locks, '' without any. Letter and count like the marks of the core (R2 P1),
    short enough for the box (the line is clipped in a narrow window, the detail panel shows it whole)."""
    if not isinstance(counts, dict):
        return ''
    return ' '.join(f'{k}{_as_int(counts.get(k))}' for k in LOCK_ORDER if _as_int(counts.get(k)) > 0)


def _local(node: SchemaNode, ll: Optional[dict], tr):
    if _nodata(node, ll, tr):
        return
    node.lines = [f"{tr('sy_stations')} {ll.get('stations', 0)}", f"{tr('sy_open')} {ll.get('open', 0)}"]
    node.state = ACTIVE if ll.get('open') else (OK if ll.get('stations') else OFF)


def digi_off(d: Optional[dict]) -> bool:
    """No digi switched on: no enabled digi station in the config ('cfg_mode' '') and no managed digi link
    still running. Counted frames do not light it then: the port's digi buffer also sends frames that are no
    digipeat (DM answers, send_digi_frame). Without 'cfg_mode' (no config to ask) the box stays as counted."""
    return isinstance(d, dict) and d.get('cfg_mode') == '' and not _as_int(d.get('active'))


def _digi(node: SchemaNode, d: Optional[dict], tr):
    if _nodata(node, d, tr):
        return
    if digi_off(d):
        node.state, node.lines = OFF, [tr('sy_off')]
        return
    active = _as_int(d.get('active'))                  # L3: links of the managed digi
    l2_min = _as_int(d.get('l2_min'))                  # L2: frames repeated in the last minute
    count = [str(active)] if active or not l2_min else []
    if l2_min:
        count.append(f"{l2_min}/min")
    node.lines = [f"{tr('sy_lg_active')} {' · '.join(count)}"]
    ports = d.get('ports') or {}
    if ports:       # mode per port with traffic in the last minute; else the mode of the config
        node.lines.append(' '.join(f"P{pid} {p.get('mode', '')}" for pid, p in sorted(ports.items(), key=lambda kv: str(kv[0]))))
    elif d.get('cfg_mode'):
        node.lines.append(str(d['cfg_mode']))
    for route in list(d.get('routes') or [])[:2]:
        src_port, dst_port = route[0], route[1]
        node.lines.append(f"P{src_port}→{'?' if dst_port is None else 'P' + str(dst_port)}")
    node.notes = [f"P{pid}: {p.get('mode', '')} · L2 {_as_int(p.get('l2_min'))}/min · L3 {_as_int(p.get('l3'))}"
                  for pid, p in sorted(ports.items(), key=lambda kv: str(kv[0]))]
    node.state = ACTIVE if active or d.get('l2_active') else OK


def _rx_echo(node: SchemaNode, d: Optional[dict], tr):
    """RX-Echo (PRIO 31): switch, number of rules, the first two rules; every rule with its calls in the
    detail panel ('all' without a call filter)."""
    if _nodata(node, d, tr):
        return
    rules = list(d.get('rules') or [])
    node.lines = [tr('sy_on') if d.get('on') else tr('sy_off'), f"{tr('sy_rules')} {len(rules)}"]
    node.lines += [f"P{src}→P{dst}" for src, dst, _calls in rules[:2]]
    node.notes = [f"P{src} → P{dst}: {', '.join(calls) if calls else tr('sy_all')}" for src, dst, calls in rules]
    node.state = OK if d.get('on') else OFF


def rx_echo_edges(d: Optional[dict], nodes: Dict[str, SchemaNode]) -> List[SchemaEdge]:
    """One line per port box that takes part in a rule: source ports point to the echo box, target ports get
    the arrow from it, a port that is both has arrows both ways. Folded ports ('+n') get no line, and neither
    do ports on the IP side (AXIP): their line would cross the security box - the rule stays in the box text."""
    roles: Dict[str, set] = {}
    for src, dst, _calls in list((d or {}).get('rules') or []):
        roles.setdefault(f'port:{src}', set()).add('src')
        roles.setdefault(f'port:{dst}', set()).add('dst')
    edges = []
    for nid in sorted(roles):
        if nid not in nodes or getattr(nodes[nid], 'side', '') != 'radio':
            continue
        edge = SchemaEdge(nid, 'rx_echo', '')     # no label: the box says it, the port side is crowded
        edge.arrow = 'both' if len(roles[nid]) == 2 else ('last' if 'src' in roles[nid] else 'first')
        edges.append(edge)
    return edges


def _bbs(node: SchemaNode, b: Optional[dict], tr, view: Optional['SchemaView'] = None, prev=None):
    if _nodata(node, b, tr):
        return
    node.lines = [f"{tr('sy_fwd_active')} {b.get('active', 0)}  {tr('sy_queue')} {b.get('queued', 0)}"]
    # PRIO 4 SY6: forward throughput from fwd_state rx_bytes / tx_bytes (all forward links since the start, DEV-BBS
    # f2cf73441) as for the port boxes; an older core without them: no line, nothing guessed
    rx, tx = b.get('rx_bytes'), b.get('tx_bytes')
    if view is not None and isinstance(rx, int) and isinstance(tx, int):
        view.counters[node.id] = (rx, tx)
        rrx, rtx = _rate(prev, node.id, rx, tx, view.ts)
        if rrx is not None:
            view.rates[node.id] = (rrx, rtx)
        dec = decimal_sep(tr)
        node.lines += [f'▲ {fmt_rate(rtx, dec)}', f'▼ {fmt_rate(rrx, dec)}']
    if b.get('last_error'):
        node.state = WARN
        node.lines.append(str(b.get('last_error')))      # whole: the box cuts it, its tooltip shows it (R48)
    else:
        node.state = ACTIVE if b.get('active') else OK


def _aprs(node: SchemaNode, a: Optional[dict], tr):
    if _nodata(node, a, tr):
        return
    node.lines = [f"{tr('sy_beacon')} {tr('sy_on') if a.get('beacon') == 'ok' else tr('sy_off')}",
                  f"Digi {tr('sy_on') if a.get('digi') else tr('sy_off')}"]
    # GUI-59 (user): the I-Gate directions belong to APRS (what is forwarded), one per line
    node.lines += [f"{label} {_igate_dir(a, key, tr)}" for key, label in IGATE_DIRS]
    node.state = OK


def security_note(p: dict, sec: Optional[Tuple[str, str]], sec_lines: Optional[list], tr) -> str:
    """Detail line of a port box (GUI-59): is this port registered with security, and how."""
    if sec_lines is None:
        return f"Security: {tr('sy_no_data')}"
    if sec is not None:
        registered = any(str(x.get('service', '')) == sec[0] and x.get('port_id') == p.get('id') for x in sec_lines)
        return tr('sy_sec_reg' if registered else 'sy_sec_unreg_ip').format(f'{sec[0]} / {sec[1]}')
    if str(p.get('typ', '')) in OUTGOING_TYPES:
        return tr('sy_sec_outgoing')
    return tr('sy_sec_unreg')


def security_line_of(p: dict, sec_lines: Optional[list]) -> Optional[Tuple[str, str]]:
    """(service, PROTO) of the port's line to the security box, or None.
    line_states known: the transport entry registered for this port id (proto from register_service).
    A server port for IP clients (SECURED_TYPES: AXIP, Telnet, TNC-EMU server) always has its line: without
    a registration it is shown 'not watched' (GUI-59), never left out. No line_states: '?'."""
    typ = str(p.get('typ', ''))
    fallback = SECURED_TYPES.get(typ)
    if sec_lines is not None:
        for x in sec_lines:
            service = str(x.get('service', ''))
            if service not in OWN_BOX_SERVICES and x.get('port_id') == p.get('id'):
                proto = str(x.get('proto') or (fallback[1] if fallback else '')).upper()
                return service, proto
    if fallback is not None:
        return fallback
    return None


def _port(view: SchemaView, p: dict, slot, side: str, prev, tr):
    pid = p.get('id')
    node = SchemaNode(f'port:{pid}', 'port', f"P{pid} {p.get('typ', '')}", slot, side)
    rx, tx = p.get('rx_bytes'), p.get('tx_bytes')
    if isinstance(rx, int) and isinstance(tx, int):
        view.counters[node.id] = (rx, tx)
    rrx, rtx = _rate(prev, node.id, rx, tx, view.ts)
    if rrx is not None:
        view.rates[node.id] = (rrx, rtx)
    dec = decimal_sep(tr)
    # one value per line: the boxes are narrow (GUI-49), a cut rate would be worse than a taller box
    node.lines = [str(p.get('name', ''))[:22], f'▲ {fmt_rate(rtx, dec)}', f'▼ {fmt_rate(rrx, dec)}']
    if str(p.get('typ', '')) in OUTGOING_TYPES:     # TCP client: no security line by design (GUI-48)
        node.lines.append(tr('sy_outgoing'))
    if not p.get('running', True):
        node.state = OFF
        node.lines[1:] = [tr('sy_off')]
    else:
        node.state = ACTIVE if (rrx or rtx) else OK
    view.nodes[node.id] = node


def _mcast(view: SchemaView, m: Optional[dict], slot, prev, tr):
    node = SchemaNode('mcast', 'service', 'MCAST', slot, 'ip')
    view.nodes['mcast'] = node
    if _nodata(node, m, tr):
        return
    if not m.get('active', True):
        node.state, node.lines = OFF, [tr('sy_off')]
        return
    node.lines = [f"{tr('sy_members')} {m.get('members', '–')}",
                  f"{tr('sy_channels')} {len(m.get('channels') or {}) if 'channels' in m else '–'}"]
    # R49 (user): active while its packet counters rise - before it was always OK, also with traffic
    rate = _pkt_rate(view, prev, 'mcast', m.get('rx_pkts'), m.get('tx_pkts'))
    node.state = ACTIVE if rate else OK


def _pkt_rate(view: SchemaView, prev: Optional[SchemaView], node_id: str, rx, tx) -> float:
    """ packets/s rx + tx since the last view (0.0: none, unknown or a counter restart) """
    if not isinstance(rx, int) or not isinstance(tx, int):
        return 0.0
    view.pkts[node_id] = (rx, tx)
    old = prev.pkts.get(node_id) if prev is not None else None
    if old is None:
        return 0.0
    dt = view.ts - prev.ts
    if dt <= 0 and old == (rx, tx):             # same snapshot again: keep the last rate
        rate = prev.pkt_rates.get(node_id, 0.0)
    elif dt <= 0 or rx < old[0] or tx < old[1]:
        rate = 0.0
    else:
        rate = (rx - old[0] + tx - old[1]) / dt
    if rate:
        view.pkt_rates[node_id] = rate
    return rate


def web_plain(area: dict) -> bool:
    """A running web area that listens unencrypted on the network: no TLS, not only on this computer and not
    behind a reverse proxy (that one does TLS) - DEV-Web WEB>GUI-2/3."""
    return bool(area.get('running')) and not area.get('tls') and not area.get('loopback') \
        and not area.get('proxy')


def web_protection(area: dict, tr) -> str:
    """PRIO 48: how a running area is reached, short for the box: TLS | Proxy (TLS at the reverse proxy) |
    local (only this computer); '' = unencrypted on the network (the box warns in its own line)"""
    if area.get('tls'):
        return 'TLS'
    if area.get('proxy'):
        return 'Proxy'
    if area.get('loopback'):
        return tr('sy_web_local')
    return ''


def _web(view: SchemaView, w: Optional[dict], slot, tr, conv: Optional[dict] = None):
    """SW1: one service box for the web access (areas BBS and sys); addresses only in the detail panel.
    PRIO 48: per running area its protection (TLS / Proxy / local) in the box, an area that is off gets a line
    too while another one runs, and the converse users over the BBS web page (PRIO 42, converse 'web')."""
    node = SchemaNode('web', 'service', 'WEB', slot, 'ip')
    view.nodes['web'] = node
    if _nodata(node, w, tr):
        return
    areas = w.get('areas') or {}
    states, lines, idle = [], [], []
    for area in ('bbs', 'sys'):
        st = areas.get(area) or {}
        label = area.upper()
        problem = str(st.get('problem') or '')
        if st.get('running'):
            view.web_services.append(WEB_SERVICES[area])
            n = _as_int(st.get('sessions'))
            how = web_protection(st, tr)
            lines.append(f"{label} ●{NBSP + str(n) if n else ''}" + (f" · {how}" if how else ''))
            states.append(ACTIVE if n else OK)
            if area == 'bbs' and isinstance(conv, dict) and _as_int(conv.get('web')):
                lines.append(f"↳ Converse {_as_int(conv.get('web'))}")
            addr = st.get('address') or ['', '']
            node.notes.append(f"{label}: {addr[0]}:{addr[1]}, {tr('sy_web_sessions')} {n}, "
                              f"TLS {_onoff(bool(st.get('tls')), tr)}"
                              + (', proxy' if st.get('proxy') else ''))
            if web_plain(st):
                lines.append(f"⚠ {label} {tr('sy_web_plain')}")
                states.append(WARN)
        elif problem not in ('', 'off'):
            lines.append(f"{label} ✖ {tr('sy_web_no_start')}")
            states.append(WARN)
            node.notes.append(f"{label}: {problem}")
        else:
            idle.append(f"{label} ○")
        if area == 'sys' and not w.get('sys_available', True):
            node.notes.append(tr('sy_web_sys_na'))
    if not states:
        node.state, node.lines = OFF, [tr('sy_off')]
        return
    node.lines = lines + idle               # the areas that are off last, so both areas are always named
    for state in (WARN, ACTIVE, OK):
        if state in states:
            node.state = state
            break


SERVICE_LINES = {'mqtt': 'mqtt', 'prp': 'prp', 'ftp': 'ftp'}     # box -> security service of its line
MQTT_STATE = {'connected': ACTIVE, 'connecting': OK, 'waiting': WARN, 'auth_failed': FAULT, 'tls_failed': FAULT,
              'off': OFF}
SERVICE_RANK = {WARN: 0, FAULT: 0, ACTIVE: 1, OK: 1, OFF: 2, NODATA: 2}     # shown first: disturbed, active


def _mqtt(view: SchemaView, q: Optional[dict], tr):
    """ PRIO 107/133: the MQTT client (MqttService.status: state and counters, never the broker) """
    if q is None:
        return                              # no source (an older core): no box, nothing guessed
    node = SchemaNode('mqtt', 'service', 'MQTT', (4, 0), 'ip')
    view.nodes['mqtt'] = node
    if not isinstance(q, dict):             # another form: there, but nothing known (masked: build_view, R78)
        node.state, node.lines = NODATA, [tr('sy_no_data')]
        return
    state = str(q.get('state') or 'off')
    node.state = MQTT_STATE.get(state, NODATA)
    mark = {ACTIVE: '●', OK: '◐', WARN: '⚠', FAULT: '✖', OFF: '○'}.get(node.state, '?')
    node.lines = [f"{mark} {tr('sy_mqtt_' + state) if state in MQTT_STATE else state}"]
    if _as_int(q.get('queued')):
        node.lines.append(f"{tr('sy_mqtt_queued')} {_as_int(q.get('queued'))}")
    node.notes.append(f"{tr('sy_mqtt_sent')} {_as_int(q.get('sent'))}, {tr('sy_mqtt_dropped')} "
                      f"{_as_int(q.get('dropped'))}")


def _ip_srv(view: SchemaView, d: Optional[dict], tr):
    """ PRIO 105/133: PoPT's servers over the NET/ROM IP (counts of core/routing/ip/ip_servers.state). A remote
    GUI may get it masked ('***', PRIO 137): build_view gives None here and shows the box as hidden (R78) """
    if d is None:
        return
    node = SchemaNode('ip_srv', 'service', tr('sy_ip_srv'), (4, 0), 'ip')
    view.nodes['ip_srv'] = node
    if not isinstance(d, dict):             # another form: there, but nothing known - as MQTT (R78)
        node.state, node.lines = NODATA, [tr('sy_no_data')]
        return
    on, up = _as_int(d.get('on')), _as_int(d.get('listening'))
    wait, err = _as_int(d.get('waiting')), _as_int(d.get('error'))
    if not on:
        node.state, node.lines = OFF, [f"○ {tr('sy_off')}"]
        return
    node.lines = [f"● {up}/{on} {tr('sy_ip_listening')}"]
    if wait:
        node.lines.append(f"◐ {wait} {tr('sy_ip_waiting')}")
    if err:
        node.lines.append(f"✖ {err} {tr('sy_ip_error')}")
    node.state = WARN if err or (wait and not up) else ACTIVE if up else OK


def _plain_service(view: SchemaView, sid: str, title: str, d: Optional[dict], tr):
    """ PRIO 133: the place of a service whose owner delivers schema.state[sid] = {running, sessions, problem}
    (FTP 145/148, PRP console / remote GPIO 104/106, FS/PACSAT); without that part no box """
    if d is None:
        return
    node = SchemaNode(sid, 'service', title, (4, 0), 'ip')
    view.nodes[sid] = node
    if not isinstance(d, dict):             # another form: there, but nothing known - as MQTT (R78)
        node.state, node.lines = NODATA, [tr('sy_no_data')]
        return
    problem = str(d.get('problem') or '')
    if d.get('running'):
        n = _as_int(d.get('sessions'))
        node.lines = [f"● {tr('sy_web_sessions')}{NBSP}{n}"]
        node.state = ACTIVE if n else OK
    elif problem not in ('', 'off'):
        node.state, node.lines = WARN, [f"✖ {tr('sy_web_no_start')}"]
        node.notes.append(problem)
    else:
        node.state, node.lines = OFF, [f"○ {tr('sy_off')}"]


def place_services(view: SchemaView, ip_row: int, tr):
    """ PRIO 133: the service boxes into the IP column under the ports, in SERVICE_ORDER. Too many for the rows
    left: the disturbed first, then the active ones, the quiet ones folded into one '+n' box (last row) - shown
    boxes keep the fixed order, so a box never jumps over another one """
    present = [view.nodes[sid] for sid in SERVICE_ORDER if sid in view.nodes]
    rows = max(SERVICE_ROWS_MIN, MAX_IP_ROWS - ip_row)
    if len(present) <= rows:
        shown, hidden = present, []
    else:
        ranked = sorted(present, key=lambda n: (SERVICE_RANK.get(n.state, 2), SERVICE_ORDER.index(n.id)))
        keep = {n.id for n in ranked[:rows - 1]}
        shown = [n for n in present if n.id in keep]
        hidden = [n for n in present if n.id not in keep]
    for row, node in enumerate(shown):
        node.slot = (4, ip_row + row)
    for node in hidden:
        del view.nodes[node.id]
    if hidden:
        more = SchemaNode(SVC_MORE, 'more', f'+{len(hidden)}', (4, ip_row + len(shown)), 'ip')
        more.lines = [', '.join(n.title for n in hidden)]
        more.notes = [f"{n.title}: {n.lines[0] if n.lines else tr('sy_no_data')}" for n in hidden]
        worst = min((SERVICE_RANK.get(n.state, 2) for n in hidden), default=2)
        more.state = OFF if worst == 2 else OK
        view.nodes[SVC_MORE] = more


def _rgui(view: SchemaView, w: Optional[dict], tr, sec_state=None):
    """ PRIO 133 b (user): the remote GUI listener in a box of its own at the top, always - 'off' in grey; its
    state, port, TLS and the logged-in clients (only numbers; the address in the detail panel). A remote admin
    looking at the schema is one of the counted clients. Data: schema.state['web'] - areas['gui'] (web/service
    status) and gui_cfg (core/schema_sources: enabled, port, tls, remote_system - no address) """
    node = SchemaNode('rgui', 'service', tr('sy_rgui'), RGUI_SLOT, '')
    view.nodes['rgui'] = node
    if _nodata(node, w, tr):
        return
    st = (w.get('areas') or {}).get('gui') or {}
    cfg = w.get('gui_cfg') if isinstance(w.get('gui_cfg'), dict) else {}
    running = bool(st.get('running'))
    addr = st.get('address') if running else None
    port = addr[1] if isinstance(addr, (list, tuple)) and len(addr) >= 2 else cfg.get('port')
    tls = bool(st.get('tls')) if running else bool(cfg.get('tls'))
    how = 'TLS' if tls else (tr('sy_web_local') if (st.get('loopback') if running else cfg.get('loopback', True))
                             else tr('sy_rgui_no_tls'))
    problem = str(st.get('problem') or '')
    port_text = f"{tr('sy_rgui_port')} {port}" if port else ''
    if running:
        n = _as_int(st.get('sessions'))
        node.lines = [f"● {tr('sy_rgui_clients')}{NBSP}{n}", ' · '.join(x for x in (port_text, how) if x)]
        node.state = ACTIVE if n else OK
        node.notes.append(f"{tr('sy_rgui')}: {addr[0]}:{addr[1]}" if isinstance(addr, (list, tuple)) and
                          len(addr) >= 2 else tr('sy_rgui'))
    elif problem not in ('', 'off'):
        node.lines = [f"✖ {tr('sy_web_no_start')}", port_text]
        node.state = WARN
        node.notes.append(problem)
    else:
        node.lines = [f"○ {tr('sy_off')}", ' · '.join(x for x in (port_text, how) if x)]
        node.state = OFF
    node.lines = [x for x in node.lines if x]
    if cfg.get('remote_system') and running:
        node.lines.append(f"⚠ {tr('sy_rgui_system')}")       # the same rule as the setup check (wz_ck_rgui_*)
        if node.state in (OK, ACTIVE):
            node.state = WARN
    if running and not tls and not st.get('loopback'):
        node.lines.append(f"⚠ {tr('sy_web_plain')}")
        node.state = WARN
    if running and isinstance(sec_state, (tuple, list)) and len(sec_state) == 2 and sec_state[1] == 'down':
        node.state = FAULT                  # PRIO 133 c: the remote GUI needs the running security system


def mail_running(mail) -> list:
    """ the names of the running mail servers in bbs.mailsrv_state (no data: none) """
    if not isinstance(mail, Mapping):
        return []
    return [name for name in MAIL_SERVERS if isinstance(mail.get(name), Mapping) and mail[name].get('running')]


def mail_local(bind) -> bool:
    """ a mail server that listens only on this computer """
    host = str(bind or '').strip('[]').lower()
    return host == 'localhost' or host == '::1' or host.startswith('127.')


def mail_protection(st: dict, tr) -> str:
    """ R63: how a running mail server is reached: TLS | local (only this computer) | '' (plain on the network) """
    if st.get('tls'):
        return 'TLS'
    if mail_local(st.get('bind')):
        return tr('sy_web_local')
    return ''


def _mail(view: SchemaView, mail: Optional[dict], slot, tr):
    """R63: one service box for the mail servers of the BBS (POP3, NNTP, SMTP; bbs.mailsrv_state of DEV-BBS), like the
    web box: per running server its state and protection, addresses only in the detail panel. No box while no
    server runs (nor without the data: the query is admin only)."""
    running = mail_running(mail)
    if not running:
        return
    node = SchemaNode('mail', 'service', 'MAIL', slot, 'ip')
    view.nodes['mail'] = node
    states, lines = [], []
    for name in running:
        st = mail[name]
        label = name.upper()
        view.mail_services.append(name)
        n = _as_int(st.get('clients'))
        how = mail_protection(st, tr)
        lines.append(f"{label} ●{NBSP + str(n) if n else ''}" + (f" · {how}" if how else ''))
        states.append(ACTIVE if n else OK)
        if not how:                         # plain on the network: its own line, as the web box (PRIO 48)
            lines.append(f"⚠ {label} {tr('sy_web_plain')}")
            states.append(WARN)
        node.notes.append(f"{label}: {st.get('bind') or '*'}:{st.get('port')}, {tr('sy_web_sessions')} {n} "
                          f"({_as_int(st.get('logged_in'))}), TLS {_onoff(bool(st.get('tls')), tr)}")
    node.lines = lines
    for state in (WARN, ACTIVE, OK):
        if state in states:
            node.state = state
            break


CONV_MARK = {'up': '●', 'connecting': '◐', 'idle': '✕', 'off': '○', 'held': '■'}   # readable without colour
CONV_BOX_PARTNERS = 3           # partner lines in the box; all of them in the detail panel


def _converse(node: SchemaNode, c: Optional[dict], ts: float, tr):
    """SC1: host links of the converse (DEV-Converse host_status()); up = ACTIVE, dialing longer than 60 s or
    an error = WARN (like APRS-IS, CONVERSE>GUI-2 C1).
    PRIO 47: with the details of sources.converse_details() also the local users, the users at the partners,
    the channels and one line per host partner; the box is no longer 'off' while local users talk."""
    if _nodata(node, c, tr):
        return
    details = any(k in c for k in ('users', 'remote', 'channels', 'partners'))
    state = str(c.get('state', 'off'))
    if state in ('off', 'none') and not details:
        node.state, node.lines = OFF, [tr('sy_off' if state == 'off' else 'sy_conv_none')]
        return
    if state in ('off', 'none'):
        node.state = OFF
        node.lines = [f"Host {tr('sy_off')}" if state == 'off' else tr('sy_conv_none')]
    else:
        _converse_host(node, c, ts, tr)
    if details:
        _converse_details(node, c, tr)
    host = str(c.get('hostname') or '')
    if host:
        node.notes.append(f"Host {host}-{_as_int(c.get('ssid'))}" if c.get('ssid') else f"Host {host}")


def _converse_details(node: SchemaNode, c: dict, tr):
    users, remote = c.get('users'), c.get('remote')
    if users is not None or remote is not None:
        line = f"{tr('sy_users')} {_as_int(users)}"
        if _as_int(remote):
            line += f" · {tr('sy_conv_remote')} {_as_int(remote)}"
        node.lines.append(line)
    if c.get('channels') is not None:
        node.lines.append(f"{tr('sy_channels')} {_as_int(c.get('channels'))}")
    partners = [p for p in c.get('partners') or () if isinstance(p, dict)]
    for p in partners[:CONV_BOX_PARTNERS]:
        node.lines.append(f"{CONV_MARK.get(p.get('state'), '?')} {p.get('name', '')}"
                          + (f" {_as_int(p.get('remote'))}" if _as_int(p.get('remote')) else ''))
    if len(partners) > CONV_BOX_PARTNERS:
        node.lines.append(f"+{len(partners) - CONV_BOX_PARTNERS}")
    for p in partners:
        word = tr(f"sy_conv_st_{p.get('state')}") if p.get('state') in CONV_MARK else str(p.get('state', ''))
        text = f"{CONV_MARK.get(p.get('state'), '?')} {p.get('name', '')} {p.get('call', '')}: {word}"
        if _as_int(p.get('remote')):
            text += f", {tr('sy_users')} {_as_int(p.get('remote'))}"
        if p.get('locked'):
            text += f", {tr('sy_locked')}"
        if p.get('reason') and p.get('state') != 'up':
            text += f" – {first_sentence(str(p['reason']))}"
        node.notes.append(text)
    if node.state == OFF and (_as_int(users) or _as_int(remote)):
        node.state = ACTIVE                 # host links off, but local users talk: not 'off' (user picture)
    node.notes.append(tr('sy_conv_hint'))


def _converse_host(node: SchemaNode, c: dict, ts: float, tr):
    """host line and state of the box while host linking is on (SC1, unchanged)"""
    state = str(c.get('state', 'off'))
    up, active, locked = _as_int(c.get('up')), _as_int(c.get('active')), _as_int(c.get('locked'))
    links = f"Links {up}/{active}"
    since = c.get('since')
    waited = ts - since if isinstance(since, (int, float)) and ts else 0
    if state == 'up':
        node.state, node.lines = ACTIVE, [links]
    elif state == 'connecting':
        node.state = WARN if waited > CONV_CONNECTING_WARN_S else OK
        node.lines = [f"{tr('sy_igate_connecting')} {up}/{active}"]
    else:                                   # error
        node.state, node.lines = WARN, [f"⚠ {links}"]
        if c.get('reason'):
            node.notes.append(first_sentence(str(c.get('reason'))))
    if c.get('participants') is not None and c.get('users') is None:     # without details: the count (SC1)
        node.lines.append(f"{tr('sy_users')} {_as_int(c.get('participants'))}")
    if locked:
        node.lines.append(f"{tr('sy_locked')} {locked}")
        if node.state in (OK, ACTIVE):
            node.state = WARN


def aprs_srv_running(srv) -> bool:
    return isinstance(srv, Mapping) and bool(srv.get('running'))


def aprs_srv_line(srv, tr) -> str:
    """ R63: the built-in APRS server in the APRS-IS box: state, clients and reach (local / private / Internet;
        Internet with a warning mark, the box turns yellow) """
    n = _as_int(srv.get('clients'))
    how = {'local': tr('sy_web_local'), 'private': tr('sy_d_mc_private'), 'public': 'Internet'}.get(
        str(srv.get('exposure') or ''), '')
    line = f"Server ●{NBSP + str(n) if n else ''}" + (f" · {how}" if how else '')
    return ('⚠ ' + line) if srv.get('exposure') == 'public' else line


def _aprsis(view: SchemaView, a: Optional[dict], slot, tr, srv=None):
    node = SchemaNode('aprsis', 'service', 'APRS-IS', slot, 'ip')
    view.nodes['aprsis'] = node
    server = [aprs_srv_line(srv, tr)] if aprs_srv_running(srv) else []
    if _nodata(node, a, tr):
        if server:
            node.lines = server + node.lines
        return
    igate = a.get('igate', 'off')
    node.lines = [f"I-Gate {tr('sy_igate_' + igate) if igate in ('off', 'connecting', 'up') else igate}"]
    for key, label in (('rx_per_min', 'RX'), ('tx_per_min', 'TX')):     # GUI-59: the traffic, RX and TX
        if a.get(key) is not None:
            node.lines.append(f"{label} {a.get(key)}/min")
    node.state = {'up': ACTIVE, 'connecting': WARN}.get(igate, OFF)
    if server:
        node.lines += server
        if srv.get('exposure') == 'public':
            node.state = WARN
        elif node.state == OFF:
            node.state = ACTIVE if _as_int(srv.get('clients')) else OK


IGATE_DIRS = (('rf_to_is', 'RF→IS'), ('is_to_rf', 'IS→RF'))


def _igate_dir(a: dict, key: str, tr) -> str:
    # IS->RF can be locked by the user's decision (APRS>GUI-3): 'locked', not just 'off'
    if key == 'is_to_rf' and a.get('is_to_rf_locked'):
        return tr('sy_locked')
    return _onoff(a.get(key), tr)


def _onoff(value, tr) -> str:
    return '?' if value is None else (tr('sy_on') if value else tr('sy_off'))


def igate_arrow(a: Optional[dict]) -> str:
    """Arrow heads on the APRS-IS line (a = APRS-IS, b = APRS): RF->IS points to APRS-IS ('first'),
    IS->RF to APRS ('last'). Unknown or closed direction: no head; I-Gate not up: none."""
    if not a or a.get('igate') != 'up':
        return 'none'
    to_is, to_rf = a.get('rf_to_is') is True, a.get('is_to_rf') is True
    return {(True, True): 'both', (True, False): 'first', (False, True): 'last'}.get((to_is, to_rf), 'none')


def _edge_state(a: Optional[SchemaNode], b: Optional[SchemaNode]) -> str:
    states = {n.state for n in (a, b) if n is not None}
    for s in (FAULT, OFF, NODATA, WARN, ACTIVE):
        if s in states:
            return s
    return OK


# ------------------------------------------------------------------ security (DEV-Security line_states)
def first_sentence(text: str) -> str:
    """'Schutz aktiv. Ruhig: 0 Ereignisse …' -> 'Schutz aktiv.' (the box has room for one short line)."""
    head, dot, _rest = text.partition('. ')
    return head + '.' if dot else text


SECURITY_STATE = {'ok': OK, 'busy': ACTIVE, 'off': OFF, 'down': FAULT}     # system_state() -> box state


def _security(view: SchemaView, lines: Optional[list], ports: list, tr, state=None):
    node = view.nodes['security']
    if lines is None:                       # no line_states yet: '?' on the lines, no guessing (N23)
        node.state, node.lines = NODATA, [tr('sy_no_data')]
        for e in view.edges:
            if e.b == 'security':
                e.sec_level = None
                e.sec_text = tr('sy_no_data')
        return
    by_key = {(str(x.get('service', '')), x.get('port_id')): x for x in lines}
    by_service = {}
    for x in lines:
        by_service.setdefault(str(x.get('service', '')), x)
    pid_of = {f"port:{p.get('id')}": p.get('id') for p in ports}     # the id as the source gave it
    alerts = 0
    for e in view.edges:
        if not e.sec_service:
            continue
        if e.sec_service in (WEB_LINE, MAIL_LINE):  # web/mail: the weaker protection of the running ones (W2)
            names = view.web_services if e.sec_service == WEB_LINE else view.mail_services
            found = [by_service[x] for x in names if x in by_service]
            entry = min(found, key=lambda x: SEC_ORDER.index(x.get('level')) if x.get('level') in SEC_ORDER
                        else 0) if found else None
        elif e.sec_service in OWN_BOX_SERVICES + (RGUI_SERVICE,) + tuple(SERVICE_LINES.values()):
            # one line_states entry: radio ports / MCast / remote GUI / MQTT, PRP ...
            entry = by_service.get(e.sec_service)
        else:                                       # transport: exactly this port, never another one's
            entry = by_key.get((e.sec_service, pid_of.get(e.a)))
        if entry is None:
            e.sec_level, e.sec_text = 'empty', tr('sy_not_watched')
            continue
        e.sec_level = str(entry.get('level', 'empty'))
        e.sec_alarm = str(entry.get('alarm', 'calm'))
        e.sec_text = str(entry.get('sentence', ''))
        e.sec_service = str(entry.get('service', ''))
        if e.sec_alarm == 'alert':
            alerts += 1
            if e.state in (OK, ACTIVE):
                e.state = WARN
    full = sum(1 for x in lines if x.get('level') == 'full')
    # one count per line: the box is narrow in the security window tab (GUI-46, no '…' cut)
    node.lines = [f"{tr('sy_sec_lines')} {len(lines)}", f"{tr('sy_sec_full')} {full}",
                  f"{tr('sy_sec_alerts')} {alerts}"]
    node.state = WARN if alerts else OK
    if isinstance(state, (tuple, list)) and len(state) == 2:     # the same sentence as the overview tab
        text, code = state
        node.lines.insert(0, first_sentence(str(text)))
        node.state = SECURITY_STATE.get(str(code), node.state) if not alerts else WARN


# ------------------------------------------------------------------ connections and their path
def path_of(row: dict, ports: list, nodes: Dict[str, SchemaNode]) -> List[str]:
    """Stages a connection passes, from the outside in. Uses row['path'] when the collector gives it
    (agreed with DEV-CLI); otherwise derived from kind/port/digi/link/bbs. Only ids present in nodes."""
    given = row.get('path')
    if isinstance(given, (list, tuple)) and given:
        return [str(x) for x in given if str(x) in nodes]
    typ_of = {p.get('id'): str(p.get('typ', '')) for p in ports}
    port = row.get('port')
    kind = str(row.get('kind', ''))
    uid = str(row.get('uid', ''))
    end = 'bbs' if row.get('bbs') else 'cli'
    if row.get('converse_link'):
        end = 'converse'                # GUI-2-115: a converse host link is served by CONVERSE, not the CLI
    elif row.get('routing_link'):
        end = 'router'                  # link setup / neighbour: the router's line, no CLI user (R34)
    elif not row.get('bbs') and (row.get('outgoing') or row.get('terminal')):
        end = ''                        # sysop terminal, outgoing without a user: served by the host itself
    if uid.startswith('LL'):
        path = ['host', 'local']
    elif kind == 'l4':
        path = ['router', 'host', end]
    elif kind == 'host':
        telnet = [pid for pid, t in typ_of.items() if t == 'TELNET']
        start = f'port:{port}' if port in typ_of else (f'port:{telnet[0]}' if telnet else '')
        path = [start, 'security', 'host', end]
    else:
        start = f'port:{port}'
        if row.get('digi'):
            path = [start, 'digi', f"port:{row.get('digi_out', port)}"]
        elif port_side(typ_of.get(port, '')) == 'ip':
            path = [start, 'security', 'host', 'router' if row.get('link') else end]
        else:
            path = [start, 'host', 'router' if row.get('link') else end]
    return [n for n in path if n and n in nodes]


def _conns(view: SchemaView, rows: Optional[list], ports: list, tr):
    cli = view.nodes['cli']
    if rows is None:
        cli.state, cli.lines = NODATA, [tr('sy_no_data')]
        return
    users = 0
    for row in rows:
        path = path_of(row, ports, view.nodes)
        warnings = [e.sec_text for e in view.path_edges(path) if e.sec_alarm == 'alert' and e.sec_text]
        view.conns.append(SchemaConn(row, path, warnings))
        # only users at the CLI / node count (R34 user report: link setups and forwards counted as users)
        users += is_cli_user(row, path)
    cli.lines = [f"{tr('sy_users')} {users}"]
    cli.state = ACTIVE if users else OK
    edge = view.edge('host', 'cli')     # the box is active only together with its line
    if edge is not None:
        if users and edge.state == OK:
            edge.state = ACTIVE
        elif not users and edge.state == ACTIVE:
            edge.state = OK


# R49 (user): these inner lines took their state from their boxes only - P1 AXIP ended lit at SECURITY and
# nothing after it was. Their activity now comes from the traffic over them alone; WARN/FAULT/OFF of a box stay.
TRAFFIC_ONLY = (('security', 'host'), ('router', 'host'), ('mcast', 'security'))
KEEP_STATES = (FAULT, OFF, NODATA)         # a line in one of these shows that, traffic or not


def _conn_rate(view: SchemaView, prev: Optional[SchemaView], conn: SchemaConn) -> float:
    """ B/s rx + tx of one connection since the last view (0.0: none or unknown) """
    if not isinstance(conn.rx, int) or not isinstance(conn.tx, int):
        return 0.0
    key = f'conn:{conn.uid}'
    view.counters[key] = (conn.rx, conn.tx)
    old = prev.counters.get(key) if prev is not None else None
    if old is None:
        return 0.0
    dt = view.ts - prev.ts
    if dt <= 0 and old == (conn.rx, conn.tx):
        rate = prev.conn_rates.get(conn.uid, 0.0)
    elif dt <= 0 or conn.rx < old[0] or conn.tx < old[1]:
        rate = 0.0
    else:
        rate = (conn.rx - old[0] + conn.tx - old[1]) / dt
    if rate:
        view.conn_rates[conn.uid] = rate
    return rate


def _traffic(view: SchemaView, prev: Optional[SchemaView]):
    """ R49: line activity apart from the box state, from the same paths as the path mode: every line on the
        path of a connection with traffic in the last period is ACTIVE, as thick as the sum of their rates.
        Traffic through SECURITY (a lit line into it, MCast packets) makes the box and its line to the host
        ACTIVE; its alarm states keep their place. A WARN box (e.g. the router) stays WARN, its line shows the
        traffic: both stay visible. """
    load: Dict[Tuple[str, str], float] = {}
    for conn in view.conns:
        rate = _conn_rate(view, prev, conn)
        if rate <= 0:
            continue
        for e in view.path_edges(conn.path):
            load[e.key] = load.get(e.key, 0.0) + rate
    mcast = view.pkt_rates.get('mcast', 0.0) if view.nodes.get('mcast') is not None else 0.0
    if mcast and view.nodes['mcast'].state == ACTIVE:
        e = view.edge('mcast', 'security')
        if e is not None:
            load[e.key] = load.get(e.key, 0.0) + mcast       # packets/s: only for the line's thickness
    into = [e for e in view.edges if e.b == 'security' and (e.rate > 0 or e.key in load)]
    through = sum(max(e.rate, load.get(e.key, 0.0)) for e in into)
    sec_host = view.edge('security', 'host')
    if through and sec_host is not None:
        load[sec_host.key] = max(load.get(sec_host.key, 0.0), through)
    for e in view.edges:
        traffic = load.get(e.key, 0.0)
        if (e.a, e.b) in TRAFFIC_ONLY:
            # the boxes' final states (SECURITY gets its state after the lines were made); a lit box alone
            # does not light the line any more
            e.state = _edge_state(view.nodes.get(e.a), view.nodes.get(e.b))
            if e.state == ACTIVE:
                e.state = OK
            if e.sec_alarm == 'alert' and e.state == OK:      # as _security: an alarm on the line itself
                e.state = WARN
        if not traffic:
            continue
        e.rate = max(e.rate, traffic)
        if e.state in KEEP_STATES or e.sec_alarm == 'alert':
            continue
        e.state = ACTIVE
    sec = view.nodes.get('security')
    if sec is not None and sec.state == OK and into:
        sec.state = ACTIVE


def is_cli_user(row: dict, path: List[str]) -> bool:
    """a session at the CLI / node: path ends at 'cli'; never a routing link, forward, digi, sysop terminal
    or outgoing connection without a user"""
    if not path or path[-1] != 'cli':
        return False
    return not (row.get('routing_link') or row.get('bbs') or row.get('digi') or row.get('terminal')
                or row.get('outgoing') or row.get('converse_link'))


def _header(view: SchemaView):
    rx = [r[0] for r in view.rates.values() if r[0] is not None]
    tx = [r[1] for r in view.rates.values() if r[1] is not None]
    view.header['rate_rx'] = sum(rx) if rx else None
    view.header['rate_tx'] = sum(tx) if tx else None
    view.header['conns'] = None if view.sources.get('conns') == 'none' else len(view.conns)
    view.header['warnings'] = sum(1 for n in view.nodes.values() if n.state in (WARN, FAULT))
