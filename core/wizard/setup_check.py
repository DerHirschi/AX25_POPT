"""
'Check the setup' (DEV-Wizard S9, plan §5 'Einrichtung prüfen'). Tk-free, reads only.

check_setup() looks at a copy of the configuration (stations, ports, beacons, locator, APRS) and returns
findings: what is missing or risky, each with a level, a text key and, where one exists, the wizard
that fixes it ('port', 'beacon') or 'settings' for the settings window. Nothing is changed, nothing is
opened, nothing is sent: the display shows the list and offers the fixes.

Typical findings (plan §1.3): station on no port (W5), port without station, two ports on the same
device / UDP / TCP port, Telnet without node station or open to the network with guest login, beacon
with an unknown call or port, beacon too often, beacons switched off globally, no or short locator,
APRS-IS to RF switched on. R66 gap list: the mailbox call is a node station (hint), User DB sync without partners
(info, only when the partner list is known). R69 (DEV-APRS/berichte/BEFUND_R69_APRS_NEULING.md L7 with L2-L6): own
APRS beacons that are on but cannot go out - no port, interval 0, no symbol, position 0/0, the global beacon switch
off, only AXIP ports with no target. R70 L5 (audit R69): the remote GUI open on the network, system access
(gui.remote_system) on. R71 M4 (audit R70): PACSAT server without a port, on a port without a baud rate or a
gone port, without files, with an invalid send window; hole requests without a port or without reception.
R71 (PRIO 93): own APRS bulletins that are on but never go out - bad id or text, interval outside the limits, no
port or a gone port, user bulletins without a port; active lines while the master switch is off.
"""
from __future__ import annotations

import ipaddress
from collections.abc import Mapping

from core.wizard import checks

LEVEL_ERROR = 'error'
LEVEL_WARN = 'warn'
LEVEL_INFO = 'info'
LEVELS = (LEVEL_ERROR, LEVEL_WARN, LEVEL_INFO)

FIX_PORT = 'port'           # port wizard (W2)
FIX_BEACON = 'beacon'       # beacon wizard (W3)
FIX_SETTINGS = 'settings'   # settings window (stations / ports / beacons)
FIX_BBS = 'bbs_settings'    # BBS settings window (R66 gap list 2)
FIX_UDS = 'uds'             # User DB sync window, partner list (R66 gap list 5)
FIX_FILES = 'files'         # settings, page file transfer (R66 gap list 7: PACSAT)
FIX_APRS = 'aprs'           # APRS assistant (R69 L7: symbol, interval, position, ports of the own beacon)
FIX_APRS_BLN = 'aprs_bln'   # APRS settings, page 'Bulletins (send)' (R71, PRIO 93: own bulletins)
FIX_RGUI = 'remote_gui'     # settings, page remote GUI (R70 L5: open on the network, system access)
FIX_ROUTING = 'routing'     # routing window, Configuration > IP (R71 gap audit L1: servers over the NET/ROM IP)
FIX_USERDB = 'userdb'       # User DB window (R72 PRIO 109); area 'rights': its tab 'Remote Rights'
APRS_INET_PORT = 'I-NET'    # ax25aprs.aprs_constant.APRS_INET_PORT_ID (APRS-IS): a port of an APRS beacon too
                            # (DEV-APRS, APRS>PLAN-WIZARD-5); copied, this module stays pure

MIN_BEACON_MINUTES = 10
LOCAL_BINDS = checks.LOCAL_HOST_NAMES
NO_STATION_TYPES = ('TELNET',)       # telnet ports carry the node station in parm_telnet


class Finding:

    def __init__(self, level: str, text_key: str, args: tuple = (), fix: str = '', area: str = ''):
        self.level = level
        self.text_key = text_key
        self.args = tuple(args)
        self.fix = fix
        self.area = area

    def __repr__(self):
        return f'Finding({self.level}, {self.text_key}, {self.args}, fix={self.fix!r})'


def _port_label(port_id, cfg) -> tuple:
    return port_id, str((cfg or {}).get('parm_PortName', '') or '')


def _addr_key(cfg):
    """ What two ports must not share: (kind, value) or None. TCP servers share one kind (Telnet, KISS TCP
    server, TNC2 emulator), so do serial devices (KISS serial port, TNC2 emulator) - DEV-TNC E4. """
    typ = cfg.get('parm_PortTyp', '')
    parm = tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
    if typ == 'AXIP':
        return typ, checks.to_int(parm[1])
    if typ in ('TELNET', 'TNC-EMU-TCP-SRV'):
        return 'TCP', checks.to_int(parm[1])
    if typ == 'KISSSER':
        return 'SERIAL', str(parm[0])
    if typ == 'AX25KERNEL':
        return typ, str(parm[0])
    if typ == 'TNC2-EMU':
        emu = cfg.get('parm_tnc2emu') or {}
        transport = emu.get('transport', 'tcp')
        if transport == 'tcp':
            return 'TCP', checks.to_int(emu.get('tcp_port', 10093))
        if transport == 'serial':
            return 'SERIAL', str(emu.get('ser_dev', '') or '')
        if transport == 'pty':
            return 'PTY', str(emu.get('pty_link', '') or '')
        return None
    if typ == 'KISSTCP':
        host = str(parm[0]).strip().lower()
        return typ, ('localhost' if host in LOCAL_BINDS else host, checks.to_int(parm[1]))
    return None


def _check_ports(ports: dict, calls: set, node_calls: set) -> list:
    out = []
    on_port = set()
    seen = {}
    for port_id, cfg in sorted(ports.items()):
        cfg = cfg or {}
        typ = cfg.get('parm_PortTyp', '')
        label = _port_label(port_id, cfg)
        key = _addr_key(cfg)
        if key is not None and key[1] not in (None, '', 0):
            if key in seen:
                out.append(Finding(LEVEL_ERROR, 'wz_ck_port_clash', (seen[key], port_id), FIX_SETTINGS, 'port'))
            else:
                seen[key] = port_id
        if typ == 'TELNET':
            telnet = cfg.get('parm_telnet') or {}
            station = checks.clean_call(telnet.get('station', ''))
            if not station or station not in node_calls:
                out.append(Finding(LEVEL_ERROR, 'wz_ck_telnet_no_node', label, FIX_SETTINGS, 'port'))
            else:
                on_port.add(station)
            bind = str((tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('',))[0]).strip().lower()
            if bind not in LOCAL_BINDS:
                if telnet.get('guest_login'):
                    out.append(Finding(LEVEL_WARN, 'wz_ck_telnet_open_guest', label, FIX_SETTINGS, 'port'))
                else:
                    out.append(Finding(LEVEL_INFO, 'wz_ck_telnet_open', label, '', 'port'))
            continue
        port_calls = [checks.clean_call(c) for c in (cfg.get('parm_StationCalls') or []) if c]
        if not port_calls:
            out.append(Finding(LEVEL_WARN, 'wz_ck_port_no_station', label, FIX_SETTINGS, 'port'))
        for call in port_calls:
            if call in calls:
                on_port.add(call)
            else:
                out.append(Finding(LEVEL_WARN, 'wz_ck_port_unknown_call', label + (call,), FIX_SETTINGS, 'port'))
    return out, on_port


def _aprs_beacons_on(aprs_ais: dict) -> list:
    """ [(call, cfg)] of the own APRS beacons the planner would run: on and with a call (as _start_aprs_BeaconTask) """
    beacons = (aprs_ais or {}).get('aprs_beacons') or {}
    if not isinstance(beacons, dict):
        return []
    out = []
    for key, cfg in beacons.items():
        cfg = cfg if isinstance(cfg, dict) else {}
        call = checks.clean_call(cfg.get('be_from', '') or '')
        if call in ('', 'NOCALL') or not cfg.get('be_enabled', False):
            continue
        out.append((call or str(key), cfg))
    return sorted(out, key=lambda item: item[0])


def _zero(value) -> bool:
    try:
        return float(value or 0) == 0.0
    except (TypeError, ValueError):
        return True


def _aprs_beacons_off(aprs_ais: dict) -> list:
    """ calls of the own APRS beacons set up (a call) but switched off (L4: off by intent, a hint says it) """
    beacons = (aprs_ais or {}).get('aprs_beacons') or {}
    if not isinstance(beacons, dict):
        return []
    calls = [checks.clean_call((cfg or {}).get('be_from', '') or '') for cfg in beacons.values()
             if isinstance(cfg, dict) and not cfg.get('be_enabled', False)]
    return sorted(c for c in calls if c not in ('', 'NOCALL'))


def _has_locator(*values) -> bool:
    for value in values:
        loc = checks.clean_locator(value or '')
        if loc and not checks.check_locator(loc):
            return True
    return False


def _check_aprs_beacons(aprs_ais: dict, ports: dict, routing_on: bool, locator: str = '') -> list:
    """ R69 L7: what keeps an own APRS beacon that is on from going out (hints only, nothing is changed);
    rules agreed with DEV-APRS (APRS>PLAN-WIZARD-4) """
    out = []
    beacons = _aprs_beacons_on(aprs_ais)
    for call, cfg in beacons:
        raw_ports = cfg.get('be_ports') or []
        raw_ports = raw_ports if isinstance(raw_ports, (list, tuple)) else []
        valid = [p for p in (checks.to_int(x) for x in raw_ports) if p is not None and p in ports]
        inet = any(str(x).strip().upper() == APRS_INET_PORT for x in raw_ports)
        if not valid and not inet:
            out.append(Finding(LEVEL_ERROR, 'wz_ck_aprs_no_port', (call,), FIX_APRS, 'aprs'))
        sched = cfg.get('be_scheduler_cfg') or {}
        try:
            minutes = float(sched.get('repeat_min', 0) or 0)
        except (TypeError, ValueError):
            minutes = 0
        if sched.get('set_interval', True) and minutes <= 0:
            out.append(Finding(LEVEL_WARN, 'wz_ck_aprs_interval', (call,), FIX_APRS, 'aprs'))
        if not cfg.get('be_symbol'):
            out.append(Finding(LEVEL_ERROR, 'wz_ck_aprs_no_symbol', (call,), FIX_APRS, 'aprs'))
        if valid and not inet and not routing_on and all(
                str((ports.get(p) or {}).get('parm_PortTyp', '')).upper() == 'AXIP'
                and not (ports.get(p) or {}).get('parm_axip_Multicast', False) for p in valid):
            out.append(Finding(LEVEL_WARN, 'wz_ck_aprs_axip', (call,), FIX_SETTINGS, 'aprs'))
    ais = aprs_ais or {}
    # no position: 0/0 and no valid locator (ais_loc, then the own one) - as schedule.tasks.APRSbeaconTask.
    # beacon_position of DEV-APRS (L5, feature/aprs-r69-port0): the beacon is then not sent, a WARNING in the log
    if beacons and _zero(ais.get('ais_lat')) and _zero(ais.get('ais_lon')) \
            and not _has_locator(ais.get('ais_loc'), locator):
        out.append(Finding(LEVEL_WARN, 'wz_ck_aprs_pos_zero', (), FIX_APRS, 'aprs'))
    for call in _aprs_beacons_off(aprs_ais):
        out.append(Finding(LEVEL_INFO, 'wz_ck_aprs_off', (call,), FIX_APRS, 'aprs'))
    return out


def _check_beacons(beacons: list, ports: dict, calls: set, beacon_switch: bool, aprs_on: bool = False) -> list:
    out = []
    any_on = aprs_on                # R69 L6: the global switch holds the APRS beacons too
    for i, beacon in enumerate(beacons or []):
        beacon = beacon or {}
        call = checks.clean_call(beacon.get('own_call', ''))
        dest = checks.clean_call(beacon.get('dest_call', ''))
        port_id = checks.to_int(beacon.get('port_id'))
        enabled = bool(beacon.get('is_enabled'))
        name = (call or '?', dest or '?', '-' if port_id is None else port_id)
        if call in ('', 'NOCALL'):
            continue        # the beacon settings keep such tabs; they never send
        any_on = any_on or enabled
        if call not in calls:
            out.append(Finding(LEVEL_WARN, 'wz_ck_beacon_call', name, FIX_SETTINGS, 'beacon'))
        if port_id not in ports:
            out.append(Finding(LEVEL_ERROR if enabled else LEVEL_WARN, 'wz_ck_beacon_port', name, FIX_SETTINGS,
                               'beacon'))
        if not enabled:
            continue
        sched = beacon.get('scheduler_cfg') or {}
        try:
            minutes = float(sched.get('repeat_min', 0) or 0)
        except (TypeError, ValueError):
            minutes = 0
        if sched.get('set_interval', True) and 0 < minutes < MIN_BEACON_MINUTES:
            out.append(Finding(LEVEL_WARN, 'wz_ck_beacon_often', name + (int(minutes) or minutes,), FIX_SETTINGS,
                               'beacon'))
        if beacon.get('typ', 'Text') == 'Text' and not str(beacon.get('text', '')).strip():
            out.append(Finding(LEVEL_WARN, 'wz_ck_beacon_empty', name, FIX_SETTINGS, 'beacon'))
    if any_on and not beacon_switch:
        out.append(Finding(LEVEL_INFO, 'wz_ck_beacon_switch_off', (), '', 'beacon'))
    return out


def _loopback(host) -> bool:
    """ as web.web_cfg.is_loopback: 'localhost' or a loopback address; '', 0.0.0.0, ::, a name or anything not
    readable counts as open (SECURITY>PLAN-WIZARD-5 a, fail-closed) """
    text = str(host or '').strip().strip('[]')
    if text.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _bln_label(line) -> str:
    """ 'BLN3', 'BLN2CLUB' of a sysop line as stored; printable ASCII, at most 9 characters ('?' if none) """
    raw = (str(line.get('id', '') or '') + str(line.get('group', '') or '')).strip().upper()
    raw = ''.join(ch for ch in raw if 0x21 <= ord(ch) <= 0x7E)
    if raw and not raw.startswith('BLN'):
        raw = 'BLN' + raw
    return raw[:9] or '?'


def _check_aprs_bulletins(aprs_ais: dict, ports: dict) -> list:
    """ R71 (PRIO 93, N128): own APRS bulletins that are switched on but never go out. The stored lines as the core
    reads them (cfg.schema.aprs_bln.normalize_line, not strict): a bad id or text drops the line, an interval
    outside 4.1 gets its factory value, a line without a port or on a port that does not exist sends nothing.
    Only active lines with the master switch on; with it off, one hint that active lines wait. """
    if not isinstance(aprs_ais, dict):
        return []
    raw = aprs_ais.get('aprs_bln_tx')
    raw = [ln for ln in raw if isinstance(ln, dict)] if isinstance(raw, (list, tuple)) else []
    active = [ln for ln in raw if ln.get('active') is True]
    master = aprs_ais.get('aprs_bln_tx_active') is True
    if not master:
        return [Finding(LEVEL_INFO, 'wz_ck_bln_off', (len(active),), FIX_APRS_BLN, 'aprs')] if active else []
    from cfg.schema.aprs_bln import normalize_line
    out = []
    for line in active:
        label = _bln_label(line)
        clean = normalize_line(line)
        if clean is None:
            out.append(Finding(LEVEL_WARN, 'wz_ck_bln_bad', (label,), FIX_APRS_BLN, 'aprs'))
            continue
        if 'interval_min' in line and line.get('interval_min') != clean['interval_min']:
            out.append(Finding(LEVEL_WARN, 'wz_ck_bln_interval', (label, clean['interval_min']), FIX_APRS_BLN,
                               'aprs'))
        if not clean['ports']:
            out.append(Finding(LEVEL_WARN, 'wz_ck_bln_noport', (label,), FIX_APRS_BLN, 'aprs'))
        for port_id in clean['ports']:
            if port_id not in ports:
                out.append(Finding(LEVEL_WARN, 'wz_ck_bln_port_gone', (label, port_id), FIX_APRS_BLN, 'aprs'))
    if aprs_ais.get('aprs_bln_user_tx') is True and not aprs_ais.get('aprs_bln_user_ports'):
        out.append(Finding(LEVEL_WARN, 'wz_ck_bln_user_noport', (), FIX_APRS_BLN, 'aprs'))
    return out


def _hours_ok(spec) -> bool:
    """ cfg.ft_cfg.hours_ok (DEV-FileTransfer, R71): '' or a valid 'HH-HH'. Without it (older cfg.ft_cfg, which turned
    an invalid window into '' itself) nothing is said. """
    try:
        from cfg.ft_cfg import hours_ok
    except ImportError:
        return True
    try:
        return bool(hours_ok(spec))
    except Exception:   # noqa: BLE001 - not known: nothing is said
        return True


def _check_pacsat(ft: dict, ports: dict, out_files=None) -> list:
    """ R71 M4 (audit R70): PACSAT server and hole requests that are on but cannot work. The GUI tab refuses a
    switch without a port (gui/settings/ft_model.NOPORT_ERR); an import, the console or a hand edit do not.
    out_files: files in data/ft_pacsat/out/ (int) or None = not known (nothing said). """
    out = []
    if ft.get('pb_tx_enabled') is True:
        tx_ports = list(ft.get('pb_tx_ports') or [])
        if not tx_ports:
            out.append(Finding(LEVEL_WARN, 'wz_ck_pb_tx_noport', (), FIX_FILES, 'ft'))
        for port_id in tx_ports:
            cfg = ports.get(port_id)
            if cfg is None:
                out.append(Finding(LEVEL_WARN, 'wz_ck_pb_tx_port_gone', (port_id,), FIX_FILES, 'ft'))
            elif (checks.to_int((cfg or {}).get('parm_baud')) or 0) <= 0:
                # ax25/ax25_ft/pacsat/pb_link.baud: no baud rate, no air time - the server never sends there
                out.append(Finding(LEVEL_WARN, 'wz_ck_pb_tx_nobaud', _port_label(port_id, cfg), FIX_SETTINGS,
                                   'ft'))
        if tx_ports and out_files == 0:
            out.append(Finding(LEVEL_INFO, 'wz_ck_pb_tx_nofiles', (), FIX_FILES, 'ft'))
        if not _hours_ok(ft.get('pb_tx_hours', '')):
            # FILETRANSFER>PLAN-WIZARD-1: an invalid send window stays stored and means never (fail-closed)
            out.append(Finding(LEVEL_WARN, 'wz_ck_pb_tx_hours', (), FIX_FILES, 'ft'))
    if ft.get('pb_req_enabled') is True:
        if not ft.get('pb_req_ports'):
            out.append(Finding(LEVEL_WARN, 'wz_ck_pb_req_noport', (), FIX_FILES, 'ft'))
        if ft.get('pb_rx_enabled') is not True:
            out.append(Finding(LEVEL_WARN, 'wz_ck_pb_req_no_rx', (), FIX_FILES, 'ft'))
    return out


def _check_remote_gui(web_cfg) -> list:
    """ R70 L5 (audit R69, SECURITY>PLAN-WIZARD-5): the remote GUI listener (web.gui) open on the network and
    system access (gui.remote_system, only True counts as core.ui_port.net_admin.remote_system_on). Warnings, never
    an error: the user's switches (N173 F2/F3). Only the port in the text, never the address (leak rule). Open
    without TLS: since N199 it starts (home network, only private sources) - a warning on clear text, and with
    system access the warning of system access on the network as well. """
    gui = (web_cfg or {}).get('gui') if isinstance(web_cfg, dict) else None
    if not isinstance(gui, dict):
        return []
    enabled = gui.get('enabled') is True
    system = gui.get('remote_system') is True
    port = gui.get('port', '')
    tls = bool(gui.get('tls_cert')) and bool(gui.get('tls_key'))      # web.web_cfg.uses_tls
    is_open = enabled and not _loopback(gui.get('host'))
    if is_open and not tls:
        out = [Finding(LEVEL_WARN, 'wz_ck_rgui_no_tls', (port,), FIX_RGUI, 'web')]
        return out + ([Finding(LEVEL_WARN, 'wz_ck_rgui_open_system', (port,), FIX_RGUI, 'web')] if system else [])
    if is_open:
        return [Finding(LEVEL_WARN, 'wz_ck_rgui_open_system' if system else 'wz_ck_rgui_open', (port,), FIX_RGUI,
                        'web')]
    if system:
        return [Finding(LEVEL_WARN, 'wz_ck_rgui_system', (), FIX_RGUI, 'web') if enabled else
                Finding(LEVEL_INFO, 'wz_ck_rgui_system_off', (), FIX_RGUI, 'web')]
    return []


def host_dev_routes(dev: str, path: str = '/proc/net/route'):
    """ FILETRANSFER>CORE-5 3: the number of IPv4 routes of the host over dev (Linux), None when not known. Only
    reads """
    try:
        with open(path, encoding='ascii') as f:
            lines = f.read().splitlines()[1:]
    except OSError:
        return None
    return sum(1 for line in lines if line.split('\t', 1)[0].strip() == str(dev))


def _check_kernel_route(cfg, dev_routes=None) -> list:
    """ FILETRANSFER>CORE-5 3 (ftp_ipoax25.md §13.1): the kernel interface on but the host has no route into the
    radio net over it - the PoPT FTP client (a host socket) cannot reach a station there. dev_routes(dev) -> int or
    None (not known: nothing said) """
    kernel = cfg['kernel']
    if not kernel['enabled'] or not kernel['ip'] or not callable(dev_routes):
        return []
    try:
        n = dev_routes(kernel['dev'])
    except Exception:       # noqa: BLE001 - not known: nothing is said
        return []
    if n is None or n > 0:
        return []
    # only the device name in the text, never an address (§5)
    return [Finding(LEVEL_INFO, 'wz_ck_nrip_no_route', (kernel['dev'], kernel['dev']), '', 'routing')]


def _check_netrom_ip(ip_cfg, ip_forward=None, dev_routes=None) -> list:
    """ PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md §5): a server switched on for the NET/ROM IP that cannot
    work or opens too much - the kernel interface off or without its address, the host side not /32, no net a sender
    may come from, an allowed net wider than /8. IP forwarding of the host on (the LAN behind it): already with the
    kernel interface on. Only server names, nets and bit counts in the texts. """
    if not isinstance(ip_cfg, Mapping):
        return []
    from core.routing.ip.ip_config import normalize_ip_cfg
    from core.ui_port.plain import thaw
    cfg = normalize_ip_cfg(thaw(ip_cfg))    # a frozen snapshot (MappingProxyType) as well (R71 gap audit)
    on = sorted(name for name, entry in cfg['servers'].items() if entry['on'])
    kernel = cfg['kernel']
    out = []
    if ip_forward is True and (on or kernel['enabled']):
        # also without a server: KERNELIF routes into the host, its forwarding opens the LAN (SECURITY>CORE-79 3)
        out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_forward', (), '', 'routing'))
    out += _check_kernel_route(cfg, dev_routes)
    if not on:
        return out
    names = ', '.join(on)
    if not kernel['enabled'] or not kernel['ip']:
        out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_kernel_off', (names,), FIX_ROUTING, 'routing'))
    elif kernel['bits'] != 32:
        out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_bits', (kernel['bits'],), FIX_ROUTING, 'routing'))
    if not cfg['allowed_nets'] and not cfg['my_ip']:
        out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_no_nets', (names,), FIX_ROUTING, 'routing'))
    wide = [net for net in cfg['allowed_nets'] if int(net.split('/')[1]) < 8]
    if wide:
        out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_wide_net', (', '.join(wide),), FIX_ROUTING, 'routing'))
    for name, entry in sorted(cfg['servers'].items()):
        if entry['on'] and not entry['port']:
            out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_no_port', (name,), FIX_ROUTING, 'routing'))
        elif entry['on'] and entry['port'] < 1024:
            # a system port: the router opens it only for a listening PoPT listener, still say it (Testwache)
            out.append(Finding(LEVEL_WARN, 'wz_ck_nrip_low_port', (name, entry['port']), FIX_ROUTING, 'routing'))
    if 'web.bbs' in on:
        # SECURITY>WEB-51 KANN 2: as telnet - plain text over radio, the password readable; no admin login there
        out.append(Finding(LEVEL_INFO, 'wz_ck_nrip_web_plain', (), '', 'routing'))
    return out


def _check_mqtt(mqtt_cfg, paho=None) -> list:
    """ PRIO 107 (SKIZZE_MQTT_HA §2): MQTT switched on but it cannot work - paho-mqtt missing or older than 2.1,
    no broker - or the password goes in plain text over a network. Only while MQTT is on; no address in the texts.
    paho: mqtt_client.paho_check state ('ok' / 'no_paho' / 'paho_old'), None = not known. Each opens the settings
    page MQTT / Home Assistant (fix FIX_SETTINGS, area 'mqtt': gui/wizard/center_app.SETTINGS_PAGES, R72 step 6). """
    if not isinstance(mqtt_cfg, Mapping) or mqtt_cfg.get('enabled') is not True:
        return []
    out = []
    if paho == 'no_paho':
        out.append(Finding(LEVEL_WARN, 'wz_ck_mqtt_no_paho', (), FIX_SETTINGS, 'mqtt'))
    elif paho == 'paho_old':
        out.append(Finding(LEVEL_WARN, 'wz_ck_mqtt_paho_old', (), FIX_SETTINGS, 'mqtt'))
    host = str(mqtt_cfg.get('host') or '').strip()
    if not host:
        out.append(Finding(LEVEL_WARN, 'wz_ck_mqtt_no_host', (), FIX_SETTINGS, 'mqtt'))
    elif mqtt_cfg.get('tls') is not True and mqtt_cfg.get('mqtt_pass') and not _is_loopback_host(host):
        out.append(Finding(LEVEL_WARN, 'wz_ck_mqtt_plain_pass', (), FIX_SETTINGS, 'mqtt'))
    return out


RGPIO_MAX_LISTED = 4        # remote GPIO: pins without a time limit named one by one, the rest as a count


def _rgpio_pin(pin_conf):
    """ the BCM number of a gpio_cfg pin entry, None if not readable """
    try:
        pin = pin_conf.get('pin')
        return pin if type(pin) is int else int(str(pin).strip())
    except (TypeError, ValueError, AttributeError):
        return None


def _check_remote_gpio(prp_cfg, gpio_cfg, pairs=None, has_read=None, own_calls=()) -> list:
    """ R72 PRIO 106 (SKIZZE_FERN_GPIO §7, PRP_GPIO.md 5/6): remote GPIO switched on but nobody can use it, or a pin
    switchable without a time limit. Only while prp_cfg['ui_gpio_enabled'] is exactly True (off by default).
      - 'PRP over UI' off: the service never answers (WARN);
      - no pair key at all (pairs == []): nobody can read or switch (WARN, rule 3); None = not known: nothing said;
      - keys, but no peer of a pair has gpio.read (has_read(call) -> True/False/None, None = not known; rule 1);
      - a pin with remote_set and remote_max_s 0: stays on until someone switches it off (INFO, rule 2; the
        settings asked before 0 was stored).
    Read fail closed like poptGPIO.remote_gpio.remote_pin_cfg: only exactly True releases. No call in the texts
    except the pin numbers; no key, no file name. """
    if not isinstance(prp_cfg, Mapping) or prp_cfg.get('ui_gpio_enabled') is not True:
        return []
    out = []
    if prp_cfg.get('ui_enabled') is not True:
        out.append(Finding(LEVEL_WARN, 'wz_ck_rgpio_ui_off', (), FIX_SETTINGS, 'prp'))
    if isinstance(pairs, (list, tuple)):
        if not pairs:
            out.append(Finding(LEVEL_WARN, 'wz_ck_rgpio_no_key', (), FIX_SETTINGS, 'prp'))
        elif callable(has_read):
            own = {checks.clean_call(c) for c in own_calls or ()}
            peers = set()
            for pair in pairs:
                calls = [checks.clean_call(c) for c in pair[:2]] if isinstance(pair, (list, tuple)) else []
                peers.update(c for c in calls if c and c not in own)
            answers = []
            for call in sorted(peers):
                try:
                    answers.append(has_read(call))
                except Exception:   # noqa: BLE001 - not known: nothing said about this call
                    answers.append(None)
            if answers and all(a is False for a in answers):
                out.append(Finding(LEVEL_WARN, 'wz_ck_rgpio_no_right', (), FIX_SETTINGS, 'gpio'))
    unlimited = []
    for pin_conf in (gpio_cfg.values() if isinstance(gpio_cfg, Mapping) else ()):
        if not isinstance(pin_conf, Mapping):
            continue
        if pin_conf.get('remote_set') is True and pin_conf.get('remote_read') is True \
                and type(pin_conf.get('remote_max_s')) is int and pin_conf.get('remote_max_s') == 0:
            pin = _rgpio_pin(pin_conf)
            if pin is not None:
                unlimited.append(pin)
    unlimited = sorted(set(unlimited))
    if unlimited:
        shown = ', '.join(str(p) for p in unlimited[:RGPIO_MAX_LISTED])
        if len(unlimited) > RGPIO_MAX_LISTED:
            shown += f' (+{len(unlimited) - RGPIO_MAX_LISTED})'
        out.append(Finding(LEVEL_INFO, 'wz_ck_rgpio_unlimited', (shown,), FIX_SETTINGS, 'gpio'))
    return out


def _check_rx_quality(ports, ext_cfg) -> list:
    """ R72 (P99 receive quality, LISTEN_ABGLEICH_R72 D4): a Dire Wolf instance that PoPT starts for a port, whose
    command line has no '-q d': PoPT does not read it (DW_EMPFANGSGUETE 6), the column 'quality' of the MH list
    stays empty without a word. '-q h': the level lines are suppressed, no level either. The command line is
    built as at the start (core.ext_process.direwolf_gen.build_argv: '-q d' comes with the TX confirmation of
    the instance or with '-d o' in its extra arguments). INFO, one finding per port; foreign instances (not in
    ext_process) are not PoPT's to read and say nothing. """
    if not isinstance(ext_cfg, (list, tuple)) or not isinstance(ports, Mapping):
        return []
    by_name = {}
    for inst in ext_cfg:
        if isinstance(inst, Mapping) and isinstance(inst.get('name'), str) and inst.get('name'):
            by_name[inst['name']] = inst
    if not by_name:
        return []
    from core.ext_process.direwolf_gen import build_argv      # pure: builds a list, starts nothing
    from core.ext_process.rx_quality import quiet_args
    out = []
    for port_id in sorted(ports, key=str):
        cfg = ports.get(port_id)
        name = cfg.get('parm_ext_instance') if isinstance(cfg, Mapping) else None
        inst = by_name.get(name) if isinstance(name, str) else None
        if inst is None:
            continue
        try:
            quiet = quiet_args(build_argv(dict(inst, exe=str(inst.get('exe') or ''), conf=str(inst.get('conf') or ''))))
        except Exception:   # noqa: BLE001 - a broken instance is the port settings' error, not said here
            continue
        if not quiet['decode']:
            out.append(Finding(LEVEL_INFO, 'wz_ck_rxq_not_read', (port_id,), FIX_SETTINGS, 'port'))
        elif quiet['level']:
            out.append(Finding(LEVEL_INFO, 'wz_ck_rxq_no_level', (port_id,), FIX_SETTINGS, 'port'))
    return out


SHELL_CALLS_LISTED = 3      # PRP console: calls without a shell key named one by one, the rest as a count


def _check_prp_shell(prp_cfg, shell_pairs=None) -> list:
    """ R72 (PRIO 104, LISTEN_ABGLEICH_R72 D6): the PRP console switched on (prp_cfg admin_shell exactly True), but
      - no admin call may open it (admin_shell_calls empty; 'all' / '*' never count) - WARN;
      - a call in the list has no shell key with this station (shell_pairs: [(call, call)] of prp.shell_state,
        None = not known: nothing said) - WARN;
      - it may run while PoPT runs as root (admin_shell_root_ok) - WARN;
      - a limit in the file outside its range: PoPT uses the nearest bound (prp.prp_shell.limits) - INFO.
    Same reading as prp.prp_shell (exactly True, the call list through norm_calls). """
    if not isinstance(prp_cfg, Mapping) or prp_cfg.get('admin_shell') is not True:
        return []
    from prp.prp_shell import LIMITS, norm_calls        # pure: settings and their ranges, no store, no host
    out = []
    calls = norm_calls(prp_cfg.get('admin_shell_calls'))
    if not calls:
        out.append(Finding(LEVEL_WARN, 'wz_ck_shell_no_call', (), FIX_SETTINGS, 'prp'))
    elif isinstance(shell_pairs, (list, tuple)):
        keyed = set()
        for pair in shell_pairs:
            if isinstance(pair, (list, tuple)):
                keyed.update(str(c).strip().upper() for c in pair[:2])
        missing = [c for c in calls if c not in keyed]
        if missing:
            shown = ', '.join(missing[:SHELL_CALLS_LISTED])
            if len(missing) > SHELL_CALLS_LISTED:
                shown += f' (+{len(missing) - SHELL_CALLS_LISTED})'
            out.append(Finding(LEVEL_WARN, 'wz_ck_shell_no_key', (shown,), FIX_SETTINGS, 'prp'))
    if prp_cfg.get('admin_shell_root_ok') is True:
        out.append(Finding(LEVEL_WARN, 'wz_ck_shell_root', (), FIX_SETTINGS, 'prp'))
    for key, (_default, low, high) in LIMITS.items():
        if key not in prp_cfg:
            continue
        value = prp_cfg.get(key)
        if type(value) is int and not low <= value <= high:
            out.append(Finding(LEVEL_INFO, 'wz_ck_shell_limit', (key, value, min(high, max(low, value))),
                               FIX_SETTINGS, 'prp'))
    return out


def _is_loopback_host(host: str) -> bool:
    host = host.strip('[]').lower()
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


FSP_CALLS_LISTED = 3        # FS private: calls named one by one, the rest as a count
FSP_PW_SCAN_MAX = 500       # FS private: User DB entries with a SYS password looked at for file_sysop


def _listed(calls, most: int = FSP_CALLS_LISTED) -> str:
    calls = list(calls)
    shown = ', '.join(calls[:most])
    return shown + (f' (+{len(calls) - most})' if len(calls) > most else '')


def _check_ft_private(ft: dict, notify_cfg, facts) -> list:
    """ R72 PRIO 109 (SKIZZE_PRUEFREGELN_PRIO108_109 P1-P6, DEV-FileTransfer share_private / cli_cmd_share
    private_call): FS private files that nobody, or the wrong station, can see, and uploads nobody hears of.
    facts: private_facts() or None = not known (then only the config is checked):
      folders   [base call] private folders with files
      no_pw     [base call] of those: neither the base call nor an SSID has a SYS password - never shown
      ssid_pw   {base call: [SSID calls]} the base call has no SYS password, these SSIDs have their own: the SYS
                login of an SSID uses it (rights_manager.get_auth_password) and shows it the files of the base call
      release   int: calls with a SYS password and the right file_sysop (FS RELEASE ... TO), None = not known
      locked    bool: remote control locked (PRIVAT/ is shut then)
      uploads   int: complete uploads waiting in the quarantine
    share_max_file_kb 0 means the largest size, never 'shut' (cfg/ft_cfg.py): no rule (sketch P7 dropped). """
    out = []
    facts = facts if isinstance(facts, Mapping) else {}
    private = ft.get('share_private_enabled') is True
    if private:
        if ft.get('share_enabled') is not True:
            out.append(Finding(LEVEL_WARN, 'wz_ck_fsp_share_off', (), FIX_SETTINGS, 'ft_share'))
        else:
            no_pw = [str(c) for c in facts.get('no_pw') or ()]
            if no_pw:
                out.append(Finding(LEVEL_WARN, 'wz_ck_fsp_no_pw', (_listed(no_pw),), FIX_USERDB, 'userdb'))
            ssid_pw = facts.get('ssid_pw') if isinstance(facts.get('ssid_pw'), Mapping) else {}
            for base in sorted(ssid_pw):
                args = (_listed(ssid_pw[base]), str(base), str(base))
                out.append(Finding(LEVEL_WARN, 'wz_ck_fsp_ssid_pw', args, FIX_USERDB, 'userdb'))
            if facts.get('release') == 0:
                out.append(Finding(LEVEL_INFO, 'wz_ck_fsp_no_release', (), FIX_USERDB, 'rights'))
            if facts.get('locked') is True:
                out.append(Finding(LEVEL_INFO, 'wz_ck_fsp_locked', (), '', 'security'))
        # Security MUSS (SECURITY>FILETRANSFER-23): private is no secret on the air
        out.append(Finding(LEVEL_INFO, 'wz_ck_fsp_plain', (), FIX_SETTINGS, 'ft_share'))
    uploads = facts.get('uploads')
    if isinstance(uploads, int) and not isinstance(uploads, bool) and uploads > 0:
        notify = notify_cfg if isinstance(notify_cfg, Mapping) else None
        cats = notify.get('categories') if notify is not None and isinstance(notify.get('categories'), Mapping) \
            else {}
        if notify is not None and (notify.get('enabled') is not True or cats.get('ft_upload') is False):
            out.append(Finding(LEVEL_INFO, 'wz_ck_fsp_upload_silent', (uploads,), FIX_SETTINGS, 'notify'))
    return out


def private_facts(ft: dict):
    """ the facts of _check_ft_private, read in the core's process (the GUI there, or wizard.setup_check for a
    remote window): the folders on the disk (ax25_ft share_private / share_upload, names only), the SYS passwords
    of the User DB (only whether one is set, never the value), the right file_sysop, the remote lock. None if
    FS is off; a part that can not be read is left out (nothing is said about it). """
    if not isinstance(ft, Mapping) or ft.get('share_enabled') is not True:
        return None
    out = {}
    try:
        from ax25.ax25_ft import share_upload
        out['uploads'] = len(share_upload.list_uploads())
    except Exception:       # noqa: BLE001 - not known: nothing is said about uploads
        pass
    if ft.get('share_private_enabled') is not True:
        return out
    try:
        from ax25.ax25_ft import share_private, share_upload
        from UserDB.UserDBmain import USER_DB
        folders = sorted({str(c) for c, _e in share_private.list_all()})
        with_pw = {}
        for key, entry in list(USER_DB.db.items()):
            if getattr(entry, 'auth_password', None):
                with_pw[str(key).upper()] = share_upload.call_dir_name(str(key))
        no_pw, ssid_pw = [], {}
        for base in folders:
            if base in with_pw:
                continue
            ssids = sorted(c for c, b in with_pw.items() if b == base and c != base)
            if ssids:
                ssid_pw[base] = ssids
            else:
                no_pw.append(base)
        out.update(folders=folders, no_pw=no_pw, ssid_pw=ssid_pw)
        from types import SimpleNamespace
        from UserDB.rights_manager import PRPRightsManager
        rights = PRPRightsManager(SimpleNamespace(userDB=USER_DB))
        out['release'] = sum(1 for c in sorted(with_pw)[:FSP_PW_SCAN_MAX]
                             if rights.is_cli_right(c, 'file_sysop', True) is True)
    except Exception:       # noqa: BLE001 - not known: nothing is said about folders, passwords, rights
        for key in ('folders', 'no_pw', 'ssid_pw', 'release'):
            out.pop(key, None)
    try:
        from UserDB.rights_manager import remote_control_locked
        out['locked'] = remote_control_locked() is not False
    except Exception:       # noqa: BLE001
        pass
    return out


PBU_SCAN_MAX = 2000         # FS PACSAT: User DB entries with own rights looked at for pacsat_tx
PBU_LIMITS = (              # FS PACSAT (ax25_ft/pacsat/pb_user.put): the user limit, the server limit it meets
    ('pb_tx_user_max_files', 'pb_tx_max_files', -1),      # at most pb_tx_max_files - 1: the sysop keeps one
    ('pb_tx_user_max_kb', 'pb_tx_max_size_kb', 0),
)


def _check_pacsat_user(ft: dict, notify_cfg, facts) -> list:
    """ R73 PRIO 110 (SKIZZE_PRUEFREGELN_PRIO108_109 X1-X8, DEV-FileTransfer pb_user / FS PACSAT): stations with the
    right pacsat_tx that can not use it, limits that do not apply as set, puts nobody hears of. facts:
    pacsat_facts() or None = not known (nothing said):
      holders   [call] entries with the right pacsat_tx (explicit_only: only from the entry's own rights)
      no_pw     [call] of those: no SYS password (FS PACSAT needs the SYS login)
      book_broken  True: the book out_owner.json can not be read - nobody puts anything in (fail closed)
    X6 dropped: explicit_only, the level admin never has it; X7 dropped: the rotation takes the oldest, no setting. """
    facts = facts if isinstance(facts, Mapping) else {}
    holders = [str(c) for c in facts.get('holders') or ()]
    if not holders:
        return []
    out = []
    if ft.get('share_enabled') is not True:
        out.append(Finding(LEVEL_WARN, 'wz_ck_pbu_share_off', (_listed(holders),), FIX_SETTINGS, 'ft_share'))
    if ft.get('pb_tx_enabled') is not True or not ft.get('pb_tx_ports'):
        out.append(Finding(LEVEL_WARN, 'wz_ck_pbu_tx_off', (_listed(holders),), FIX_FILES, 'ft'))
    no_pw = [str(c) for c in facts.get('no_pw') or ()]
    if no_pw:
        out.append(Finding(LEVEL_WARN, 'wz_ck_pbu_no_pw', (_listed(no_pw),), FIX_USERDB, 'userdb'))
    if facts.get('book_broken') is True:
        out.append(Finding(LEVEL_WARN, 'wz_ck_pbu_book', (), '', 'ft'))
    for user_key, server_key, delta in PBU_LIMITS:
        user, server = checks.to_int(ft.get(user_key)), checks.to_int(ft.get(server_key))
        if user is not None and server is not None and user > server + delta:
            out.append(Finding(LEVEL_INFO, 'wz_ck_pbu_limit', (user_key, user, server + delta), FIX_FILES, 'ft'))
    user_kb, total_kb = checks.to_int(ft.get('pb_tx_user_max_kb')), checks.to_int(ft.get('pb_tx_user_total_kb'))
    if user_kb is not None and total_kb is not None and total_kb < user_kb:
        out.append(Finding(LEVEL_INFO, 'wz_ck_pbu_limit', ('pb_tx_user_max_kb', user_kb, total_kb), FIX_FILES, 'ft'))
    notify = notify_cfg if isinstance(notify_cfg, Mapping) else None
    if notify is not None:
        cats = notify.get('categories') if isinstance(notify.get('categories'), Mapping) else {}
        if notify.get('enabled') is not True or cats.get('pacsat_user') is False:
            out.append(Finding(LEVEL_INFO, 'wz_ck_pbu_silent', (), FIX_SETTINGS, 'notify'))
    return out


def pacsat_facts():
    """ the facts of _check_pacsat_user, in the core's process: the entries with own rights that get pacsat_tx
    (rights_manager.is_cli_right, the CLI's check), whether they have a SYS password (never its value), whether
    the book of FS PACSAT can be read. {} parts when a part can not be read (nothing is said about it). """
    out = {}
    try:
        from types import SimpleNamespace
        from UserDB.UserDBmain import USER_DB
        from UserDB.rights_manager import PRPRightsManager
        rights = PRPRightsManager(SimpleNamespace(userDB=USER_DB))
        own = [str(k) for k, e in list(USER_DB.db.items()) if isinstance(getattr(e, 'rights', None), dict)]
        holders = [c for c in sorted(own)[:PBU_SCAN_MAX] if rights.is_cli_right(c, 'pacsat_tx', True) is True]
        out['holders'] = holders
        out['no_pw'] = [c for c in holders if not rights.get_auth_password(c)]
    except Exception:       # noqa: BLE001 - not known: nothing is said about the holders
        return {}
    if out['holders']:
        try:
            from ax25.ax25_ft.pacsat import pb_user
            try:
                pb_user._load(None)     # BookBroken when it can not be read (put refuses then, fail closed)
                out['book_broken'] = False
            except pb_user.BookBroken:
                out['book_broken'] = True
        except Exception:   # noqa: BLE001 - no pb_user (older core) or not readable another way: nothing said
            pass
    return out


OP_SCAN_MAX = 2000          # remote operator: User DB base entries looked at for gui_role


def _check_operator(stations: dict, ports: dict, web_cfg, operators) -> list:
    """ PRIO 108 (berichte/SKIZZE_PRUEFREGELN_PRIO108_109.md Q1-Q6): a remote GUI account with the role operator
    works QSOs only on stations of its base call on a port, of the type USER or NO-CLI (core.ui_port.net_chan, the
    same normalizer: SECURITY>CORE-106 SOLL 3 a, exact with SSID: SOLL 3 b / 7). operators: the base calls with
    gui_role operator in effect (operator_facts), None = not known: nothing is said.
      Q1 no station of the account's call on any port        WARN  station
      Q4 stations on ports, none USER/NO-CLI (QSOs closed)    WARN  station
      Q3 it reads every USER input of these stations          INFO  remote GUI (SECURITY: the hint, no finding)
      Q5 the remote GUI off, or connect from the net off      INFO  remote GUI
    Q2 dropped (the account is the base call itself, never empty), Q6 dropped (wz_ck_rgui_no_tls says it). """
    if not operators:
        return []
    try:
        from core.ui_port.net_chan import USER_CLI_TYPES, base_call, exact_call
    except Exception:       # noqa: BLE001 - an older core without PRIO 108: nothing is said
        return []
    types = {}
    for call, cfg in (stations or {}).items():
        exact = exact_call(call)
        if exact:
            types[exact] = str((cfg or {}).get('stat_parm_cli', 'NO-CLI') or 'NO-CLI').upper()
    on_port = set()
    for cfg in (ports or {}).values():
        for call in ((cfg or {}).get('parm_StationCalls') or ()):
            if exact_call(call) in types:
                on_port.add(exact_call(call))
    no_station, wrong_type, works = [], [], []
    for op in operators:
        mine = sorted(c for c in on_port if base_call(c) == op)
        if not mine:
            no_station.append(op)
        elif not any(types[c] in USER_CLI_TYPES for c in mine):
            wrong_type.append(op)
        else:
            works.append(op)
    out = []
    if no_station:
        out.append(Finding(LEVEL_WARN, 'wz_ck_op_no_station', (_listed(no_station),), FIX_SETTINGS, 'station'))
    if wrong_type:
        out.append(Finding(LEVEL_WARN, 'wz_ck_op_type', (_listed(wrong_type),), FIX_SETTINGS, 'station'))
    if works:
        out.append(Finding(LEVEL_INFO, 'wz_ck_op_reads_all', (_listed(works),), FIX_RGUI, 'web'))
        gui = (web_cfg or {}).get('gui') if isinstance(web_cfg, dict) else None
        if isinstance(gui, dict):
            if gui.get('enabled') is not True:
                out.append(Finding(LEVEL_INFO, 'wz_ck_op_gui_off', (), FIX_RGUI, 'web'))
            elif gui.get('remote_system') is not True:     # net_admin.remote_system_on: only True
                out.append(Finding(LEVEL_INFO, 'wz_ck_op_no_connect', (), FIX_RGUI, 'web'))
    return out


def operator_facts():
    """ the base calls whose remote GUI account is operator in effect (rights_manager.gui_role_of: role, own GUI
    password, not blocked - the login's rule), in the core's process. Never a password or hash. None when the
    User DB can not be read (nothing is said). """
    try:
        from UserDB.UserDBmain import USER_DB
        from UserDB.rights_manager import gui_role_of
        keys = sorted(str(k) for k in list(USER_DB.db.keys()) if '-' not in str(k))[:OP_SCAN_MAX]
        return [k for k in keys if gui_role_of(k, USER_DB) == 'operator']
    except Exception:       # noqa: BLE001 - not known
        return None


def host_ip_forward():
    """ True / False from /proc (Linux), None when not known """
    try:
        with open('/proc/sys/net/ipv4/ip_forward', encoding='ascii') as f:
            return f.read().strip() == '1'
    except OSError:
        return None


def check_setup(stations: dict = None, ports: dict = None, beacons: list = None, locator: str = '',
                beacon_switch: bool = True, aprs_ais: dict = None, aprs_igate: dict = None, bbs_cfg: dict = None,
                uds_partners=None, ft_cfg: dict = None, routing_on: bool = False, web_cfg: dict = None,
                pb_out_files=None, ip_cfg: dict = None, ip_forward=None, mqtt_cfg: dict = None,
                mqtt_paho=None, prp_cfg: dict = None, gpio_cfg: dict = None, gpio_pairs=None,
                gpio_has_read=None, ext_cfg=None, shell_pairs=None, notify_cfg=None, ft_private=None,
                pacsat=None, operators=None, kernel_routes=None) -> list:
    """
    stations: {call: station cfg} (POPT_CFG.get_stat_CFGs()); ports: {port_id: cfg}; beacons: beacon tasks;
    locator: own locator; beacon_switch: gui_cfg_beacon; aprs_ais / aprs_igate: APRS configs (or None);
    bbs_cfg: the mailbox config (or None); uds_partners: the User DB sync partners (list) or None = not known
    (no admin, no answer): then nothing is said about them; ft_cfg: the file transfer config (or None);
    routing_on: routing.enabled (UI frames on AXIP then go to the routing links); web_cfg: the web config
    (POPT_CFG.get_web_cfg(), or None): the remote GUI (R70 L5); pb_out_files: files in the PACSAT out folder
    (int) or None = not known (R71 M4); ip_cfg: routing['ip'] (or None), ip_forward: the host's IP forwarding
    (True / False / None = not known) - the servers on the NET/ROM IP (PRIO 105); mqtt_cfg: the MQTT config
    (or None), mqtt_paho: the paho state (mqtt_client.paho_check, None = not known) - PRIO 107; prp_cfg / gpio_cfg:
    the PRP and GPIO configs (or None), gpio_pairs: the PRP-UI key pairs [(call, call)] (prp.ui_keys) or None = not
    known, gpio_has_read(call) -> True / False / None: the right gpio.read, None = not known - remote GPIO (PRIO 106);
    ext_cfg: the 'ext_process' list (Dire Wolf instances PoPT starts, or None) - receive quality (P99); shell_pairs:
    the PRP console's key pairs [(call, call)] (prp.shell_state) or None = not known - PRP console (PRIO 104).
    notify_cfg: the notification config (or None), ft_private: private_facts() (or None = not known) - FS private
    (PRIO 109); pacsat: pacsat_facts() (or None = not known) - FS PACSAT (PRIO 110); operators: operator_facts()
    (or None = not known) - remote operator in the QSO (PRIO 108).
    Returns [Finding], errors first.
    """
    stations = dict(stations or {})
    ports = dict(ports or {})
    calls = set()
    node_calls = set()
    mcast_calls = set()
    for call, cfg in stations.items():
        typ = (cfg or {}).get('stat_parm_cli', '')
        call = checks.clean_call(call)
        if not call or call == 'NOCALL':
            continue
        if typ == 'MCAST':
            # the MCAST server station is not an own station (no_station, station_no_port, beacons),
            # but it exists: a port that names it is fine (wz_ck_port_unknown_call)
            mcast_calls.add(call)
            continue
        calls.add(call)
        if typ == 'NODE':
            node_calls.add(call)
    out = []
    if not calls:
        out.append(Finding(LEVEL_ERROR, 'wz_ck_no_station', (), FIX_SETTINGS, 'station'))
    if not ports:
        out.append(Finding(LEVEL_ERROR, 'wz_ck_no_port', (), FIX_PORT, 'port'))
    port_findings, on_port = _check_ports(ports, calls | mcast_calls, node_calls)
    if ports:
        for call in sorted(calls - on_port):
            out.append(Finding(LEVEL_WARN, 'wz_ck_station_no_port', (call,), FIX_SETTINGS, 'station'))
    out += port_findings
    out += _check_beacons(beacons, ports, calls, beacon_switch, bool(_aprs_beacons_on(aprs_ais)))
    out += _check_aprs_beacons(aprs_ais, ports, routing_on, locator)
    out += _check_aprs_bulletins(aprs_ais, ports)
    loc = checks.clean_locator(locator)
    if not loc:
        out.append(Finding(LEVEL_INFO, 'wz_ck_no_locator', (), FIX_SETTINGS, 'station'))
    elif checks.check_locator(loc):
        out.append(Finding(LEVEL_WARN, 'wz_ck_bad_locator', (loc,), FIX_SETTINGS, 'station'))
    ais, igate = aprs_ais or {}, aprs_igate or {}
    if ais.get('ais_active') and igate.get('igate_active') and igate.get('igate_is_to_rf'):
        out.append(Finding(LEVEL_WARN, 'wz_ck_igate_rf', (), '', 'aprs'))
    box = checks.clean_call((bbs_cfg or {}).get('user', ''))
    if box and box != 'NOCALL' and box in node_calls:
        # a hint, not an error (KOORDINATION 90): the mailbox answers on the node's call
        out.append(Finding(LEVEL_WARN, 'wz_ck_box_is_node', (box, box), FIX_BBS, 'bbs'))
    if isinstance(uds_partners, (list, tuple)) and not uds_partners:
        out.append(Finding(LEVEL_INFO, 'wz_ck_uds_none', (), FIX_UDS, 'userdb'))
    ft = ft_cfg or {}
    if ft.get('rx_enabled') and not ft.get('pb_rx_enabled'):
        # R66 gap 7: who receives files learns where PACSAT collecting is switched on (a reference, never on)
        out.append(Finding(LEVEL_INFO, 'wz_ck_pacsat_off', (), FIX_FILES, 'ft'))
    out += _check_pacsat(ft, ports, pb_out_files)
    out += _check_remote_gui(web_cfg)
    out += _check_netrom_ip(ip_cfg, ip_forward, kernel_routes)
    out += _check_mqtt(mqtt_cfg, mqtt_paho)
    out += _check_remote_gpio(prp_cfg, gpio_cfg, gpio_pairs, gpio_has_read, calls)
    out += _check_rx_quality(ports, ext_cfg)
    out += _check_prp_shell(prp_cfg, shell_pairs)
    out += _check_ft_private(ft, notify_cfg, ft_private)
    out += _check_pacsat_user(ft, notify_cfg, pacsat)
    out += _check_operator(stations, ports, web_cfg, operators)
    order = {lvl: i for i, lvl in enumerate(LEVELS)}
    return sorted(out, key=lambda f: order.get(f.level, len(LEVELS)))


def check_popt_cfg(cfg=None, beacon_switch=None, uds_partners=None, gpio_pairs=None, gpio_has_read=None,
                   shell_pairs=None) -> list:
    """ check_setup() with the values of POPT_CFG (or a config object with the same getters). gpio_pairs /
    gpio_has_read / shell_pairs: from the caller (the key stores and the rights are the core's, asked over the
    facade), None = not known: nothing is said about them. """
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    if beacon_switch is None:
        beacon_switch = bool(cfg.get_guiPARM_main_param_by_key('gui_cfg_beacon'))
    try:
        aprs_ais = cfg.get_CFG_aprs_ais()
        aprs_igate = cfg.get_CFG_aprs_igate()
    except Exception:       # older configs without APRS sections
        aprs_ais, aprs_igate = {}, {}
    try:
        bbs_cfg = cfg.get_BBS_cfg()
    except Exception:       # a config object without the mailbox
        bbs_cfg = {}
    try:
        ft_cfg = cfg.get_ft_cfg()
    except Exception:       # a config object without file transfer
        ft_cfg = {}
    try:
        routing = cfg.get_CFG_by_key('routing') or {}
        routing_on = bool(routing.get('enabled', False))
        ip_cfg = routing.get('ip') if isinstance(routing.get('ip'), Mapping) else None
    except Exception:       # a config object without routing
        routing_on, ip_cfg = False, None
    kernel_on = bool(ip_cfg) and isinstance(ip_cfg.get('kernel'), Mapping) and ip_cfg['kernel'].get('enabled') is True
    ip_forward = host_ip_forward() if ip_cfg and (kernel_on or any(
        isinstance(e, Mapping) and e.get('on') is True for e in (ip_cfg.get('servers') or {}).values())) else None
    try:
        web_cfg = cfg.get_web_cfg()
    except Exception:       # a config object without the web section
        web_cfg = None
    pb_out_files = None
    if (ft_cfg or {}).get('pb_tx_enabled') is True:
        try:
            from ax25.ax25_ft.pacsat.pb_tx import out_files      # reads only the names below data/ft_pacsat/out/
            pb_out_files = len(out_files())
        except Exception:   # noqa: BLE001 - not known: nothing is said about the files
            pb_out_files = None
    try:
        mqtt_cfg = cfg.get_mqtt_cfg()
    except Exception:       # a config object without the MQTT section
        mqtt_cfg = None
    mqtt_paho = None
    if isinstance(mqtt_cfg, Mapping) and mqtt_cfg.get('enabled') is True:
        from mqtt_client.paho_check import paho_state       # only looks, opens nothing
        mqtt_paho = paho_state()
    try:
        prp_cfg = cfg.prp_cfg
        gpio_cfg = cfg.get_gpio_cfg() if isinstance(prp_cfg, Mapping) and prp_cfg.get('ui_gpio_enabled') is True \
            else None
    except Exception:       # a config object without PRP or GPIO: nothing is said about remote GPIO
        prp_cfg, gpio_cfg = None, None
    try:
        ext_cfg = cfg.get_ext_process_cfg()
    except Exception:       # a config object without external programs
        ext_cfg = None
    try:
        notify_cfg = cfg.get_notify_cfg()
    except Exception:       # a config object without notifications
        notify_cfg = None
    ft_private = private_facts(ft_cfg)      # reads the disk and the User DB only while FS is on
    pacsat = pacsat_facts()                 # the User DB entries with own rights, the PACSAT book
    operators = operator_facts()            # the base calls with the remote GUI role operator
    return check_setup(cfg.get_stat_CFGs(), cfg.get_port_CFGs(), cfg.get_Beacon_tasks(), cfg.get_guiCFG_locator(),
                       beacon_switch, aprs_ais, aprs_igate, bbs_cfg, uds_partners, ft_cfg, routing_on, web_cfg,
                       pb_out_files, ip_cfg, ip_forward, mqtt_cfg, mqtt_paho, prp_cfg, gpio_cfg, gpio_pairs,
                       gpio_has_read, ext_cfg, shell_pairs, notify_cfg, ft_private, pacsat, operators,
                       host_dev_routes if kernel_on else None)
