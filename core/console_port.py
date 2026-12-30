"""
First port without GUI (Headless S0c).

    python3 PoPT.py --add-port                          # asks on the console
    python3 PoPT.py --add-port AXIP,0.0.0.0,10093       # AXIP: bind address, UDP port
    python3 PoPT.py --add-port KISSTCP,127.0.0.1,8001   # KISS over TCP (e.g. Direwolf): host, port
    python3 PoPT.py --add-port KISSSER,/dev/ttyUSB0,9600  # KISS TNC on a serial device: device, baud
    python3 PoPT.py --add-port 6PACK,/dev/ttyUSB0,9600    # 6PACK TNC (e.g. TNC2 with 6PACK firmware): the same
    python3 PoPT.py --add-port TELNET                   # Telnet access: 127.0.0.1, TCP port 4719
    python3 PoPT.py --add-port TELNET,0.0.0.0,10093,Telnet,MD1NOD   # bind, TCP port, name, NODE station
    python3 PoPT.py --add-port TNC2EMU,0,tcp:10095,Emu,MD2ABC       # TNC2 emulator for TF/TNC2 programs
    python3 PoPT.py --add-port TNC2EMU,intern,pty:/home/pi/tnc      # internal (no radio), PTY link
    python3 PoPT.py --add-port TNC2EMU,0,serial:/dev/ttyUSB1:9600,,MD2ABC+MD2ABD
    python3 PoPT.py --add-port TNC2EMU,0,serial:/dev/ttyUSB1:9600:7E2:rtscts       # format, RTS/CTS
    python3 PoPT.py --add-port MESHTASTIC,192.0.2.30,4403   # Meshtastic node: host + TCP port, or
    python3 PoPT.py --add-port MESHTASTIC,/dev/ttyACM0,0    #   serial device + 0
    python3 PoPT.py --add-port MESHCORE,192.0.2.31,5000     # MeshCore companion: the same (TCP default 5000)

Optional 4th value: port name. The port gets the next free port number and all
stations set up so far. Everything else (Multicast, Multiport TNC, timers)
stays with the GUI or a configuration import (--import-cfg). Mesh ports get the factory values with the
text bridge off (no guest access); channel, limits and the bridge are set in the port settings or by an
import (Lückenprüfung Meshtastic L2). Runs instead of the start
and exits; stop PoPT first.

TELNET (gap K3 of the Pi node audit, agreed with DEV-Telnet TELNET>PLAN-HEADLESS-1): built like the port
wizard does (core/wizard/port_wizard.build_port_cfg). The users log in to a station with CLI NODE: the only one,
or the 5th value when there are several; without one no port is added (it would only refuse logins).
Default bind 127.0.0.1 (Telnet is plain text, fail closed); another address only when given, with a note.
Factory values for the rest (no guest login, all link ports). The TCP port must not be used by another
Telnet port (any address), the web listeners or the APRS server of the configuration.

TNC2EMU (R43 E5, gap list of DEV-TNC, approved by KOORDINATION): TNC2EMU,RADIO,CONNECTION[,NAME[,CALL[+CALL]]].
RADIO is a port number or 'intern' (an INTERN pair, no radio). CONNECTION: tcp:PORT (bind always 127.0.0.1; a bare
number means tcp; 'tcp:' takes the next free port from 10093), pty:[LINK] or serial:DEVICE[:BAUD[:FORMAT[:rtscts]]]
(FORMAT like 8N1 or 7E2, 'rtscts' for hardware flow control; DEV-TNC R43 G3). CALL: the call
of the client program, created as a station with CLI TNC (default TNC2 behind 'intern'). Built and checked by
DEV-TNC's core ax25/ax25_ports/tnc_emu/setup.add_tnc2emu_port, the same rules as the port settings and the
wizard; this module only parses, shows the plan and writes the files.

Every TCP listener (Telnet, TNC2EMU tcp) is also checked against the other TCP listeners of the configuration
(Telnet, TNC2 emulators, KISS TCP server, converse server, web, APRS server); a port that is busy on this computer
right now or below 1024 (needs root) only gives a note (DEV-Telnet nits a-c).

Every added port goes into the audit archive (SECURITY>PLAN-HEADLESS-13: a port opens access like --web): service
'port', action 'port_add' with port number, type and transport/port numbers, never a path, device or address.

No Tk dependency, stdlib only (Python >= 3.8).
"""
import re

from cfg.constant import MAX_PORTS, KISSDEVICES, CFG_data_path
from cfg.default_config import getNew_port_cfg, port_type_defaults
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK    = 0
EXIT_ERROR = 2

# type -> (question 1, default 1, question 2, default 2)
PORT_TYPES = {
    'AXIP':    ('Bind address', '0.0.0.0', 'UDP port', ''),
    'KISSTCP': ('KISS TCP host', '127.0.0.1', 'KISS TCP port', '8001'),
    'KISSSER': ('Serial device', '/dev/ttyUSB0', 'Serial baud', '9600'),
    '6PACK':   ('Serial device', '/dev/ttyUSB0', 'Serial baud', '9600'),      # U7-1 (DEV-AX25)
    'TELNET':  ('Bind address', '127.0.0.1', 'TCP port', '4719'),
    'MESHTASTIC': ('Meshtastic node: host or serial device', '', 'TCP port (0 = default / serial)', '4403'),
    'MESHCORE': ('MeshCore companion: host or serial device', '', 'TCP port (0 = default / serial)', '5000'),
}
TELNET = 'TELNET'
TNC2EMU = 'TNC2-EMU'
TNC2EMU_WORDS = ('TNC2EMU', 'TNC2-EMU')
TNC2EMU_HELP = ('TNC2EMU,RADIO|intern,tcp:PORT|pty:[LINK]|serial:DEVICE[:BAUD[:FORMAT[:rtscts]]]'
                '[,NAME[,CALL[+CALL]]]')
CONN_HELP = 'tcp:PORT, pty:[LINK] or serial:DEVICE[:BAUD[:FORMAT[:rtscts]]]'
TELNET_BIND = '127.0.0.1'       # console default (DEV-Telnet: fail closed); the GUI form default is 0.0.0.0
TELNET_NAME = 'TEL'            # N20: a short name (the port dialog: "short name (max. 4)"); was 'Telnet'
# N20 (LUECKEN_AUDIT_GESAMT): --add-port without a name took the type word as the port's short name - up to 10
# characters (MESHTASTIC, AX25KERNEL), the port dialog says at most 4. A name given on purpose stays as it is
SHORT_NAME_MAX = 4
SHORT_NAMES = {'AXIP': 'AXIP', 'KISSTCP': 'KISS', 'KISSSER': 'KISS', '6PACK': '6PAK', 'TELNET': TELNET_NAME,
               'MESHTASTIC': 'MESH', 'MESHCORE': 'MCOR', 'TNC2-EMU': 'TNC2'}


def short_name(word: str) -> str:
    """ N20: the default short name of a port type (or of an interface name): at most SHORT_NAME_MAX characters """
    word = str(word or '')
    return SHORT_NAMES.get(word.upper(), word[:SHORT_NAME_MAX])
TELNET_BAUD = 115200            # like the port wizard
KERNEL = 'AX25KERNEL'
KERNEL_HELP = 'AX25KERNEL,INTERFACE[,NAME]'
_IFNAME = re.compile(r'^[A-Za-z0-9._-]{1,15}\Z')    # Linux interface name (IFNAMSIZ 16 with the NUL)
MESH_TYPES = ('MESHTASTIC', 'MESHCORE')
SERIAL_TNC_TYPES = ('KISSSER', '6PACK')       # one port per serial device, whatever the protocol (U7-1)
AXIP_BAUD = 115200      # like the GUI: AXIP timers are calculated with 115200


class PortSpecError(ValueError):
    pass


AUDIT_NOT_WRITTEN = 'note: audit line not written (see log)'


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline; None if missing """
    try:
        from core.security import audit_file
    except ImportError:
        return None
    return getattr(audit_file, 'audit_offline', None)


def _audit(port_id: int, typ: str, out, call: str = '', **detail) -> bool:
    """ Never raises, never stops the change; False -> one note on the console. No paths, devices, addresses. """
    fnc = _audit_fnc()
    ok = False
    try:
        if fnc is not None:
            ok = bool(fnc('port', 'port_add', call=call, by='console', port=port_id, typ=typ, **detail))
    except Exception as ex:     # noqa: the audit never stops the change
        logger.warning(f"Console-Port: audit line not written ({type(ex).__name__})")
    if not ok:
        if fnc is None:
            logger.error(f"Console-Port: no audit archive (core.security.audit_file missing): port_add {port_id}")
        out(AUDIT_NOT_WRITTEN)
    return ok


def free_port_id(port_cfgs: dict):
    for port_id in range(MAX_PORTS):
        if port_id not in port_cfgs:
            return port_id
    return None


def parse_kernel(parts) -> tuple:
    """ ['AX25KERNEL', INTERFACE, NAME] (also the old form with a 0 as second value, like the GUI stores it)
        -> (typ, interface, 0, name). Raises PortSpecError """
    parts = list(parts)
    if len(parts) > 2 and parts[2].isdigit():
        if int(parts[2]) != 0:
            raise PortSpecError(f'expected {KERNEL_HELP}')
        parts.pop(2)
    if len(parts) < 2 or len(parts) > 3 or not parts[1]:
        raise PortSpecError(f'expected {KERNEL_HELP}')
    if not _IFNAME.match(parts[1]):
        raise PortSpecError(f"interface '{parts[1]}' is no interface name (e.g. ax0)")
    name = parts[2] if len(parts) > 2 and parts[2] else short_name(parts[1])
    return KERNEL, parts[1], 0, name


def kernel_notes(interface: str, station_calls) -> list:
    """ console notes for a new AX.25 kernel port: platform, interface call (must differ from every PoPT station
        call, else the kernel answers frames to it as well), the right CAP_NET_RAW """
    import sys
    from ax25.ax25_ports.ax25Port_AX25Kernel import call_clash, raw_right_hint, read_interface_call
    if not sys.platform.startswith('linux'):
        return ['note: the AX.25 kernel port works on Linux only; this port will not start here']
    notes = []
    if_call = read_interface_call(interface)
    if not if_call:
        notes.append(f"note: interface {interface} is not there now (kissattach/axports first); PoPT checks its "
                     f"call when the port starts")
    else:
        clash = call_clash(if_call, station_calls)
        if clash:
            notes.append(f"warning: interface {interface} has the call {if_call}, the call of the PoPT station "
                         f"{clash} (compared without SSID): the kernel answers frames to it as well. Give the "
                         f"interface another call in axports/kissattach.")
        else:
            notes.append(f"note: interface {interface} has the call {if_call}")
    notes.append(f'note: {raw_right_hint()}')
    return notes


def parse_spec(spec: str):
    """ 'AXIP,0.0.0.0,10093[,name]' -> (typ, param1, param2:int, name). Raises PortSpecError """
    parts = [p.strip() for p in str(spec or '').split(',')]
    if parts[0].upper() == TELNET:
        return parse_telnet(parts)[:4]
    if parts[0].upper() == KERNEL:
        return parse_kernel(parts)
    if len(parts) < 3:
        raise PortSpecError('expected TYPE,PARAM1,PARAM2[,NAME]')
    typ = parts[0].upper()
    if typ not in PORT_TYPES:
        raise PortSpecError(f"unknown port type '{parts[0]}' (known: {', '.join(PORT_TYPES)}, {KERNEL})")
    param1 = parts[1]
    if not param1:
        raise PortSpecError(f'{PORT_TYPES[typ][0]} is empty')
    try:
        param2 = int(parts[2])
    except ValueError:
        raise PortSpecError(f"{PORT_TYPES[typ][2]} '{parts[2]}' is not a number")
    if typ in ('AXIP', 'KISSTCP') and not 1 <= param2 <= 65535:
        raise PortSpecError(f'{PORT_TYPES[typ][2]} must be 1..65535')
    if typ in MESH_TYPES and not 0 <= param2 <= 65535:
        raise PortSpecError('TCP port must be 0..65535')
    if typ in ('KISSSER', '6PACK') and param2 <= 0:
        raise PortSpecError('serial baud must be > 0')
    name = parts[3] if len(parts) > 3 and parts[3] else short_name(typ)
    return typ, param1, param2, name


def parse_telnet(parts) -> tuple:
    """ ['TELNET', HOST, PORT, NAME, STATION] (all but the first optional) -> (typ, host, port, name, station) """
    from ax25.ax25_ports.telnet.config import DEFAULT_TCP_PORT
    from core.wizard.checks import is_valid_host
    parts = list(parts) + [''] * 5
    if any(parts[5:]):
        raise PortSpecError('expected TELNET[,HOST[,PORT[,NAME[,STATION]]]]')
    host = parts[1] or TELNET_BIND
    if not is_valid_host(host):
        raise PortSpecError(f"bind address '{host}' is no IP address or host name")
    try:
        port = int(parts[2]) if parts[2] else DEFAULT_TCP_PORT
    except ValueError:
        raise PortSpecError(f"TCP port '{parts[2]}' is not a number")
    if not 1 <= port <= 65535:
        raise PortSpecError('TCP port must be 1..65535')
    return TELNET, host, port, parts[3] or TELNET_NAME, parts[4].upper()


def _is_loopback(host: str) -> bool:
    import ipaddress
    host = str(host or '').strip().strip('[]')
    if host.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def telnet_station(cfg, wanted: str = ''):
    """ -> (NODE station for the Telnet users, '') or ('', reason) """
    from cfg.constant import CLI_TYP_NODE
    nodes = sorted(str(call).upper() for call, stat in dict(cfg.get_stat_CFGs()).items()
                   if str((stat or {}).get('stat_parm_cli', '')).upper() == CLI_TYP_NODE)
    if wanted:
        if wanted in nodes:
            return wanted, ''
        return '', (f"{wanted} is no station with CLI NODE "
                    f"({', '.join(nodes) if nodes else 'there is none'})")
    if len(nodes) == 1:
        return nodes[0], ''
    if not nodes:
        return '', ("Telnet users log in to a station with CLI NODE and there is none: add one first "
                    "(--add-station CALL --cli NODE)")
    return '', f"several NODE stations: give one as 5th value TELNET,HOST,PORT,NAME,STATION ({', '.join(nodes)})"


def tcp_listener_clash(cfg, port: int) -> str:
    """ '' or what already listens on this TCP port in the configuration (any address: 0.0.0.0 covers all) """
    for port_id, other in sorted(cfg.get_port_CFGs().items()):
        parm = tuple(other.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
        typ = other.get('parm_PortTyp')
        if typ in (TELNET, 'TNC-EMU-TCP-SRV') and parm[1] == port:
            what = 'Telnet' if typ == TELNET else 'KISS TCP server'
            return f'port {port_id} ({what}) already uses TCP port {port}'
        emu = other.get('parm_tnc2emu') if typ == TNC2EMU else None
        if isinstance(emu, dict) and emu.get('transport') == 'tcp' and emu.get('tcp_port') == port:
            return f'port {port_id} (TNC2 emulator) already uses TCP port {port}'
    try:
        conv = cfg.get_converse_cfg() or {}
    except AttributeError:
        conv = {}
    if conv.get('tcp_listen') and conv.get('tcp_listen_port') == port:
        return f'the converse TCP server is set to TCP port {port}'
    try:
        web = cfg.get_web_cfg() or {}
    except AttributeError:
        web = {}
    for area, name in (('sys', 'System-Web'), ('bbs', 'BBS-Web')):
        if isinstance(web.get(area), dict) and web[area].get('port') == port:
            return f'the {name} is set to TCP port {port}'
    try:
        aprs = cfg.get_CFG_aprs_srv() or {}
    except AttributeError:
        aprs = {}
    if aprs.get('port') == port:
        return f'the APRS server is set to TCP port {port}'
    return ''


def tcp_port_notes(host: str, port: int, probe=None) -> list:
    """ notes only (DEV-Telnet nits a, c): a port below 1024 needs root; a port in use on this computer now
    (PoPT is stopped, so another program) """
    import os
    if port < 1024 and os.name == 'posix' and hasattr(os, 'geteuid') and os.geteuid() != 0:
        return [f"note: TCP port {port} is below 1024: PoPT needs root for it and will not start this port "
                f"otherwise; better use a port from 1024 up"]
    if (probe or _tcp_in_use)(host, port):
        return [f"note: TCP port {port} is in use on this computer right now (another program): the port "
                f"will not start until it is free"]
    return []


def _tcp_in_use(host: str, port: int) -> bool:
    """ True only when the bind fails with 'address in use' (an address of another computer or no right
    is no answer here) """
    import errno
    import socket
    from fnc.socket_fnc import set_listen_reuse
    bind = str(host or '').strip().strip('[]') or '0.0.0.0'
    try:
        sock = socket.socket(socket.AF_INET6 if ':' in bind else socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return False
    try:
        set_listen_reuse(sock)      # like the real listener (P11): TIME_WAIT is no use, Windows exclusive
        sock.bind((bind, port))
    except OSError as ex:
        return ex.errno == errno.EADDRINUSE or getattr(ex, 'winerror', None) == 10048    # WSAEADDRINUSE
    finally:
        sock.close()
    return False


def build_telnet_cfg(port_id: int, host: str, port: int, name: str, station: str) -> dict:
    """ like core/wizard/port_wizard.build_port_cfg for a Telnet port """
    from ax25.ax25_ports.telnet.config import FIXED_PORT_PARAMS, getNew_telnet_cfg, normalize_telnet_cfg
    cfg = build_port_cfg(port_id, TELNET, host, port, name, [])
    cfg['parm_baud'] = TELNET_BAUD
    cfg['parm_kiss_multi_master'] = -1
    cfg['parm_axip_Multicast'] = False
    telnet = getNew_telnet_cfg()
    telnet['station'] = station
    cfg['parm_telnet'] = normalize_telnet_cfg(telnet)
    cfg.update(FIXED_PORT_PARAMS)
    cfg['parm_StationCalls'] = [station]
    return cfg


def build_port_cfg(port_id: int, typ: str, param1: str, param2: int, name: str, station_calls) -> dict:
    cfg = getNew_port_cfg()
    cfg['parm_PortNr']       = int(port_id)
    cfg['parm_PortName']     = str(name)[:20]
    cfg['parm_PortTyp']      = typ
    cfg['parm_PortParm']     = (param1, int(param2))
    cfg['parm_kiss_is_on']   = typ in KISSDEVICES
    cfg.update(port_type_defaults(typ))         # U2c B3: factory values of the type (new port)
    cfg['parm_StationCalls'] = list(station_calls)
    if typ == 'AXIP':
        cfg['parm_baud'] = AXIP_BAUD
    if typ in MESH_TYPES:
        from ax25.ax25_ports.mesh.config import new_port_parts     # stdlib only, no Tk
        cfg.update(new_port_parts(typ, param1, param2))
    return cfg


# ---- TNC2EMU (R43 E5) ----------------------------------------------------------------------------------------
def parse_tnc2emu(parts) -> dict:
    """ ['TNC2EMU', RADIO, CONNECTION, NAME, CALLS] -> kwargs for add_tnc2emu_port. Raises PortSpecError """
    parts = list(parts) + [''] * 5
    if any(parts[5:]) or not parts[1] or not parts[2]:
        raise PortSpecError(f'expected {TNC2EMU_HELP}')
    radio = parts[1].strip().lower()
    if radio != 'intern':
        try:
            radio = int(radio)
        except ValueError:
            raise PortSpecError(f"radio port '{parts[1]}': a port number or 'intern'")
    conn = parts[2].strip()
    kind, sep, address = conn.partition(':')
    kind = kind.lower()
    if not sep:
        if not conn.isdigit():
            raise PortSpecError(f"connection '{conn}': {CONN_HELP}")
        kind, address = 'tcp', conn
    if kind not in ('tcp', 'pty', 'serial'):
        raise PortSpecError(f"connection '{conn}': {CONN_HELP}")
    calls = [c.strip().upper() for c in parts[4].split('+') if c.strip()]
    result = dict(radio_port=radio, transport=kind, address=address.strip(), name=parts[3].strip(), calls=calls)
    if kind == 'serial':
        result.update(_parse_serial(result['address']))
    return result


_SER_FORMAT = re.compile(r'[5-8][NEOMS](1|15|1\.5|2)', re.IGNORECASE)    # the forms of the core's parse_ser_format
_SER_FORMAT_TRY = re.compile(r'[0-9a-z.]{2,5}', re.IGNORECASE)        # after a baud: meant as a format


def _parse_serial(address: str) -> dict:
    """ 'DEVICE[:BAUD[:FORMAT[:rtscts]]]' -> address 'DEVICE[:BAUD]' (DEV-TNC's core splits the baud off) plus
    ser_format/ser_rtscts when given. The core checks the format; a format or rtscts needs the baud before it. """
    toks = address.split(':')
    extra = {}
    if toks[-1].strip().lower() == 'rtscts':
        toks.pop()
        extra['ser_rtscts'] = True
    last = toks[-1].strip() if len(toks) > 1 else ''
    if last and _SER_FORMAT.fullmatch(last):
        extra['ser_format'] = toks.pop().strip().upper()
    elif last and not last.isdigit() and toks[-2].strip().isdigit() and _SER_FORMAT_TRY.fullmatch(last):
        # e.g. 9600:9X3 - not a device name part (by-path names like '...usb-0:2:1.0-port0' have '-' in it)
        raise PortSpecError(f"serial format '{last}': like 8N1, 7E2 or 8N2")
    if extra and not (len(toks) > 1 and toks[-1].strip().isdigit()):
        raise PortSpecError(f"serial '{address}': FORMAT and rtscts only after the baud, "
                            f"serial:DEVICE:BAUD[:FORMAT[:rtscts]]")
    extra['address'] = ':'.join(toks)
    return extra


def _gui_lang(cfg) -> int:
    try:
        return int(cfg.get_guiCFG_language())
    except (AttributeError, TypeError, ValueError):
        return 1


def add_tnc2emu(cfg, spec: str, out=print, setup=None) -> int:
    """ --add-port TNC2EMU,...: checks and builds through DEV-TNC's core, then writes the files """
    if setup is None:
        from ax25.ax25_ports.tnc_emu import setup
    try:
        kwargs = parse_tnc2emu(str(spec).split(','))
    except PortSpecError as ex:
        out(f"Port not added: {ex}")
        return EXIT_ERROR
    if not list(cfg.get_stat_CFG_keys()):
        out("Port not added: no station set up yet (run --setup first)")
        return EXIT_ERROR
    lang = _gui_lang(cfg)
    plan = setup.add_tnc2emu_port(cfg, dry_run=True, **kwargs)
    if plan.errors:
        for text in setup.error_texts(plan.errors, lang):
            out(f"Port not added: {text}")
        return EXIT_ERROR
    emu = plan.cfg.get('parm_tnc2emu', {})
    if emu.get('transport') == 'tcp':
        clash = tcp_listener_clash(cfg, emu.get('tcp_port'))
        if clash:
            out(f"Port not added: {clash}")
            return EXIT_ERROR
    error = check_writable()
    if error:
        out(f"Port not added: {error}")
        return EXIT_ERROR
    before = set(dict(cfg.get_port_CFGs()))
    # the core writes new station files at once (set_stat_CFG_fm_conf): watch them before the call. Same path as
    # console_station._station_file (not imported: console_station is PoPT.py's alone, CORE>CLI-10)
    from cfg.constant import CFG_usertxt_path
    station_watch = FileWatch([f'{CFG_data_path}{CFG_usertxt_path}{call}/stat{call}.popt' for call in plan.stations])
    res = setup.add_tnc2emu_port(cfg, **kwargs)
    if res.errors or res.port_id is None:
        for text in setup.error_texts(res.errors, lang) or ['configuration refused']:
            out(f"Port not added: {text}")
        return EXIT_ERROR                       # nothing written to disk: the process ends
    radio = res.cfg.get('parm_tnc2emu', {}).get('radio_port', -1)
    port_ids = sorted((set(dict(cfg.get_port_CFGs())) - before) | {res.port_id} |
                      ({radio} if isinstance(radio, int) and radio >= 0 else set()))
    watch = FileWatch([f'{CFG_data_path}port{p}.popt' for p in port_ids])
    cfg.save_PORT_CFG_to_file()
    flushed = cfg.flush_saves(10) if hasattr(cfg, 'flush_saves') else True
    missing = watch.not_written() + station_watch.not_written()
    if missing or not flushed:
        out(f"Port {res.port_id}: not all files written ({', '.join(missing) or 'save queue'}), see log")
        logger.error(f"Console-Port: TNC2 emulator {res.port_id} not completely written")
        return EXIT_ERROR
    if emu.get('transport') == 'tcp':
        where = f"tcp 127.0.0.1:{emu.get('tcp_port')}"
    elif emu.get('transport') == 'pty':
        where = f"pty {emu.get('pty_link') or '(no link)'}"
    else:
        where = (f"serial {emu.get('ser_dev')} {emu.get('ser_baud')} {emu.get('ser_format', '8N1')}"
                 + (' RTS/CTS' if emu.get('ser_rtscts') else ''))
    radio_text = (f"intern (ports {res.intern_ids[0]}/{res.intern_ids[1]})" if res.intern_ids
                  else f"radio port {radio}")
    out(f"Port {res.port_id} added: TNC2 emulator '{res.cfg.get('parm_PortName', '')}', {where}, {radio_text}, "
        f"calls {', '.join(res.cfg.get('parm_tnc2emu', {}).get('mycalls', []))}")
    for call in res.stations:
        out(f"  station {call} (CLI TNC) created")
    for text in setup.error_texts(res.notes, lang):
        out(f"note: {text}")
    if emu.get('transport') == 'tcp':
        for note in tcp_port_notes('127.0.0.1', emu.get('tcp_port')):
            out(note)
    logger.info(f"Console-Port: port {res.port_id} added (TNC2-EMU, {emu.get('transport')})")
    detail = dict(transport=emu.get('transport'))
    if emu.get('transport') == 'tcp':
        detail['tcp_port'] = emu.get('tcp_port')
    if res.intern_ids:
        detail['intern'] = list(res.intern_ids)
    else:
        detail['radio'] = radio
    mycalls = res.cfg.get('parm_tnc2emu', {}).get('mycalls', [])
    _audit(res.port_id, TNC2EMU, out, call=mycalls[0] if mycalls else '', **detail)
    return EXIT_OK


def ask_tnc2emu(_ask, cfg, out=print) -> str:
    """ the same questions as the wizard: radio port, connection, name, call -> spec ('' = aborted) """
    from ax25.ax25_ports.tnc_emu import setup
    choices = setup.radio_ports(cfg)
    out('Radio ports: ' + (', '.join(label for _id, label in choices) or 'none') + ", or 'intern' (no radio)")
    radio = _ask('Radio port', str(choices[0][0]) if choices else 'intern')
    kind = _ask('Connection (tcp/pty/serial)', 'tcp').lower()
    default = {'tcp': str(setup.free_tcp_port(cfg.get_port_CFGs())), 'pty': '', 'serial': '/dev/ttyUSB1:9600'}
    address = _ask({'tcp': 'TCP port', 'pty': 'PTY link (empty: none)',
                    'serial': 'Serial device[:baud[:format[:rtscts]]]'}.get(kind, 'Address'), default.get(kind, ''))
    name = _ask('Port name', short_name(TNC2EMU))
    calls = _ask('Client call(s), CALL[+CALL]', 'TNC2' if radio.lower() == 'intern' else '')
    return ','.join((TNC2EMU, radio, f'{kind}:{address}', name, calls))


def ask_spec(input_fnc=input, out=print, cfg=None) -> str:
    """ Console questions -> spec string, '' = aborted """
    def _ask(prompt, default=''):
        try:
            ret = input_fnc(f"{prompt} [{default}]: " if default else f"{prompt}: ")
        except EOFError:
            return default
        return (ret or '').strip() or default

    typ = _ask(f"Port type ({'/'.join(PORT_TYPES)}/{KERNEL}/TNC2EMU)", 'AXIP').upper()
    if typ in TNC2EMU_WORDS and cfg is not None:
        return ask_tnc2emu(_ask, cfg, out=out)
    if typ == KERNEL:
        interface = _ask('Interface (kissattach/axports)', 'ax0')
        return ','.join((KERNEL, interface, _ask('Port name', short_name(interface))))
    if typ not in PORT_TYPES:
        out(f"Unknown port type '{typ}'")
        return ''
    q1, d1, q2, d2 = PORT_TYPES[typ]
    p1 = _ask(q1, d1)
    p2 = _ask(q2, d2)
    name = _ask('Port name', short_name(typ))
    return ','.join((typ, p1, p2, name))


def _port_parm(typ: str, param1: str, param2: int) -> tuple:
    """ parm_PortParm the new port gets (mesh: default TCP port, 0 for a serial device) """
    if typ in MESH_TYPES:
        from ax25.ax25_ports.mesh.config import new_port_parts
        return tuple(new_port_parts(typ, param1, param2)['parm_PortParm'])
    return param1, param2


def add_port(cfg, spec: str, out=print) -> int:
    if str(spec or '').split(',')[0].strip().upper() in TNC2EMU_WORDS:
        return add_tnc2emu(cfg, spec, out=out)
    try:
        typ, param1, param2, name = parse_spec(spec)
        wanted = parse_telnet(str(spec).split(','))[4] if typ == TELNET else ''
    except PortSpecError as ex:
        out(f"Port not added: {ex}")
        return EXIT_ERROR
    stations = list(cfg.get_stat_CFG_keys())
    if not stations:
        out("Port not added: no station set up yet (run --setup first)")
        return EXIT_ERROR
    if typ == TELNET:
        node, why = telnet_station(cfg, wanted)
        if not node:
            out(f"Port not added: {why}")
            return EXIT_ERROR
        clash = tcp_listener_clash(cfg, param2)
        if clash:
            out(f"Port not added: {clash}")
            return EXIT_ERROR
        stations = [node]
    port_cfgs = cfg.get_port_CFGs()
    port_id = free_port_id(port_cfgs)
    if port_id is None:
        out(f"Port not added: all {MAX_PORTS} ports are in use")
        return EXIT_ERROR
    parm = _port_parm(typ, param1, param2)
    for other_id, other in port_cfgs.items():
        other_typ, other_parm = other.get('parm_PortTyp'), tuple(other.get('parm_PortParm', ()))
        if other_typ == typ and other_parm == parm:
            out(f"Port not added: port {other_id} already uses {typ} {parm[0]} {parm[1]}")
            return EXIT_ERROR
        if typ in SERIAL_TNC_TYPES and other_typ in SERIAL_TNC_TYPES and other_parm[:1] == parm[:1]:
            out(f"Port not added: port {other_id} ({other_typ}) already uses the serial device {parm[0]}")
            return EXIT_ERROR
    error = check_writable()
    if error:
        out(f"Port not added: {error}")
        return EXIT_ERROR
    if typ == TELNET:
        new_cfg = build_telnet_cfg(port_id, param1, param2, name, stations[0])
    else:
        new_cfg = build_port_cfg(port_id, typ, param1, param2, name, stations)
    port_file = f'{CFG_data_path}port{port_id}.popt'
    watch = FileWatch([port_file])
    if not cfg.set_port_CFG_fm_id(port_id, new_cfg):
        out("Port not added: configuration refused")
        return EXIT_ERROR
    cfg.save_PORT_CFG_to_file()
    if watch.not_written():
        cfg.del_port_CFG_fm_id(port_id)
        out(f"Port not added: {port_file} not written (see log)")
        logger.error(f"Console-Port: {port_file} not written")
        return EXIT_ERROR
    out(f"Port {port_id} added: {typ} {new_cfg['parm_PortParm'][0]} {new_cfg['parm_PortParm'][1]} "
        f"'{new_cfg['parm_PortName']}', "
        f"stations {', '.join(stations)}")
    logger.info(f"Console-Port: port {port_id} added ({typ})")
    detail = {'AXIP': dict(transport='udp', udp_port=param2), 'KISSTCP': dict(transport='tcp', tcp_port=param2),
              'KISSSER': dict(transport='serial', baud=param2), TELNET: dict(transport='tcp', tcp_port=param2)}
    if typ in MESH_TYPES:
        mesh_port = new_cfg['parm_PortParm'][1]
        detail[typ] = dict(transport='tcp', tcp_port=mesh_port) if mesh_port else dict(transport='serial')
    if typ == KERNEL:
        detail[KERNEL] = dict(transport='kernel')
    _audit(port_id, typ, out, call=stations[0] if typ == TELNET else '', **detail.get(typ, {}))
    if typ == KERNEL:
        for note in kernel_notes(param1, stations):
            out(note)
    if typ == TELNET:
        if not _is_loopback(param1):
            out("note: Telnet is not encrypted (passwords in plain text) and this port is reachable from the "
                "network")
        out("Access: python3 PoPT.py --set-password CALL --for telnet (guests are off; without a password "
            "nobody gets in)")
        for note in tcp_port_notes(param1, param2):
            out(note)
    return EXIT_OK


def run_add_port(cfg, spec, interactive=None, input_fnc=input, out=print) -> int:
    import sys
    if not spec:
        if interactive is None:
            interactive = sys.stdin.isatty()
        if not interactive:
            out(f"No terminal: give the port as --add-port TYPE,PARAM1,PARAM2[,NAME] or {TNC2EMU_HELP}")
            return EXIT_ERROR
        spec = ask_spec(input_fnc=input_fnc, out=out, cfg=cfg)
        if not spec:
            return EXIT_ERROR
    return add_port(cfg, spec, out=out)
