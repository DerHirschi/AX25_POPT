"""
First port without GUI (Headless S0c).

    python3 PoPT.py --add-port                          # asks on the console
    python3 PoPT.py --add-port AXIP,0.0.0.0,10093       # AXIP: bind address, UDP port
    python3 PoPT.py --add-port KISSTCP,127.0.0.1,8001   # KISS over TCP (e.g. Direwolf): host, port
    python3 PoPT.py --add-port KISSSER,/dev/ttyUSB0,9600  # KISS TNC on a serial device: device, baud

Optional 4th value: port name. The port gets the next free port number and all
stations set up so far. Everything else (Telnet, Multicast, Multiport TNC, timers)
stays with the GUI or a configuration import (--import-cfg). Runs instead of the start
and exits; stop PoPT first.

No Tk dependency, stdlib only (Python >= 3.8).
"""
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
}
AXIP_BAUD = 115200      # like the GUI: AXIP timers are calculated with 115200


class PortSpecError(ValueError):
    pass


def free_port_id(port_cfgs: dict):
    for port_id in range(MAX_PORTS):
        if port_id not in port_cfgs:
            return port_id
    return None


def parse_spec(spec: str):
    """ 'AXIP,0.0.0.0,10093[,name]' -> (typ, param1, param2:int, name). Raises PortSpecError """
    parts = [p.strip() for p in str(spec or '').split(',')]
    if len(parts) < 3:
        raise PortSpecError('expected TYPE,PARAM1,PARAM2[,NAME]')
    typ = parts[0].upper()
    if typ not in PORT_TYPES:
        raise PortSpecError(f"unknown port type '{parts[0]}' (known: {', '.join(PORT_TYPES)})")
    param1 = parts[1]
    if not param1:
        raise PortSpecError(f'{PORT_TYPES[typ][0]} is empty')
    try:
        param2 = int(parts[2])
    except ValueError:
        raise PortSpecError(f"{PORT_TYPES[typ][2]} '{parts[2]}' is not a number")
    if typ in ('AXIP', 'KISSTCP') and not 1 <= param2 <= 65535:
        raise PortSpecError(f'{PORT_TYPES[typ][2]} must be 1..65535')
    if typ == 'KISSSER' and param2 <= 0:
        raise PortSpecError('serial baud must be > 0')
    name = parts[3] if len(parts) > 3 and parts[3] else typ
    return typ, param1, param2, name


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
    return cfg


def ask_spec(input_fnc=input, out=print) -> str:
    """ Console questions -> spec string, '' = aborted """
    def _ask(prompt, default=''):
        try:
            ret = input_fnc(f"{prompt} [{default}]: " if default else f"{prompt}: ")
        except EOFError:
            return default
        return (ret or '').strip() or default

    typ = _ask(f"Port type ({'/'.join(PORT_TYPES)})", 'AXIP').upper()
    if typ not in PORT_TYPES:
        out(f"Unknown port type '{typ}'")
        return ''
    q1, d1, q2, d2 = PORT_TYPES[typ]
    p1 = _ask(q1, d1)
    p2 = _ask(q2, d2)
    name = _ask('Port name', typ)
    return ','.join((typ, p1, p2, name))


def add_port(cfg, spec: str, out=print) -> int:
    try:
        typ, param1, param2, name = parse_spec(spec)
    except PortSpecError as ex:
        out(f"Port not added: {ex}")
        return EXIT_ERROR
    stations = list(cfg.get_stat_CFG_keys())
    if not stations:
        out("Port not added: no station set up yet (run --setup first)")
        return EXIT_ERROR
    port_cfgs = cfg.get_port_CFGs()
    port_id = free_port_id(port_cfgs)
    if port_id is None:
        out(f"Port not added: all {MAX_PORTS} ports are in use")
        return EXIT_ERROR
    for other_id, other in port_cfgs.items():
        if other.get('parm_PortTyp') == typ and tuple(other.get('parm_PortParm', ())) == (param1, param2):
            out(f"Port not added: port {other_id} already uses {typ} {param1} {param2}")
            return EXIT_ERROR
    error = check_writable()
    if error:
        out(f"Port not added: {error}")
        return EXIT_ERROR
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
    out(f"Port {port_id} added: {typ} {param1} {param2} '{new_cfg['parm_PortName']}', "
        f"stations {', '.join(stations)}")
    logger.info(f"Console-Port: port {port_id} added ({typ})")
    return EXIT_OK


def run_add_port(cfg, spec, interactive=None, input_fnc=input, out=print) -> int:
    import sys
    if not spec:
        if interactive is None:
            interactive = sys.stdin.isatty()
        if not interactive:
            out("No terminal: give the port as --add-port TYPE,PARAM1,PARAM2[,NAME]")
            return EXIT_ERROR
        spec = ask_spec(input_fnc=input_fnc, out=out)
        if not spec:
            return EXIT_ERROR
    return add_port(cfg, spec, out=out)
