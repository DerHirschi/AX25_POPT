"""
Setting up a TNC2-EMU port without the GUI (R43 E5/E6): one core for the console (--add-port TNC2EMU, DEV-Plan-
Headless), the port wizard (DEV-Plan-Wizard) and the port settings (gui/settings/port_settings/tnc2emu_model.py,
which takes the helpers from here). Tk-free, stdlib only.

    res = add_tnc2emu_port(POPT_CFG, radio_port=0, transport='tcp', address='10093', calls=['MD1ABC'])
    res.port_id, res.errors, res.notes, res.stations, res.intern_ids

store is POPT_CFG or an object with the same methods (get_port_CFGs, get_port_CFG_fm_id, set_port_CFG_fm_id,
get_stat_CFGs, set_stat_CFG_fm_conf). The caller writes the files and starts the ports, as it does for other
ports. errors/notes are [(field, text key, args)]; error_texts() makes text of them (11 languages).
"""
import os

from cfg.constant import CLI_TYP_TNC
from .config import (
    PORT_TYPE, NOT_RADIO_TYPES, TRANSPORTS, START_MODES, SER_BAUDS, normalize_tnc2emu_cfg, validate_tnc2emu_cfg,
)
from .emu_const import TCP_DEFAULT_PORT, pty_available, parse_ser_format

INTERN_RADIO = -2                   # parm value 'internal (no radio)' until the pair exists (T11)
INTERN_TYPE = 'INTERN'
INTERN_CALL = 'TNC2'                # default client call behind the internal pair
INTERN_BAUD = 19200                 # L2 timers of the pair (memory link): 1200 delayed the first data ~10 s
TCP_FIRST = TCP_DEFAULT_PORT        # free_tcp_port() starts here (10093)


def port_label(port_id: int, cfg: dict) -> str:
    name = str((cfg or {}).get('parm_PortName', '') or '')
    return f'{port_id}: {name}' if name else str(port_id)


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ clashes with other ports (E2)
WILD_BINDS = ('', '0.0.0.0', '::')
TCP_SERVER_TYPES = ('TELNET', 'TNC-EMU-TCP-SRV')     # other PoPT ports that listen on (bind, TCP port)
SERIAL_TYPES = ('KISSSER',)                          # other PoPT ports that open parm_PortParm[0]


def _port_parm(cfg: dict) -> tuple:
    return tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)


def _binds_overlap(a, b) -> bool:
    a, b = str(a or '').strip(), str(b or '').strip()
    return a == b or a in WILD_BINDS or b in WILD_BINDS


def _same_path(a, b) -> bool:
    a, b = str(a or '').strip(), str(b or '').strip()
    if not a or not b:
        return False
    return os.path.normpath(a) == os.path.normpath(b) or os.path.realpath(a) == os.path.realpath(b)


def clash_errors(cfg: dict, port_cfgs: dict, own_id: int = -1) -> list:
    """ Another port already uses what this emulator wants (E2): TCP port (Telnet, KISS TCP server, other
    emulator), PTY link (other emulator) or serial device (KISS serial port, other emulator).
    [(field, text key, (port label,))] """
    errors = []
    transport = cfg.get('transport')
    for port_id in sorted(port_cfgs or {}):
        other = port_cfgs[port_id] or {}
        if port_id == own_id or not other:
            continue
        typ = other.get('parm_PortTyp', '')
        parm = _port_parm(other)
        emu = normalize_tnc2emu_cfg(other.get('parm_tnc2emu')) if typ == PORT_TYPE else None
        label = port_label(port_id, other)
        if transport == 'tcp':
            listen = None
            if typ in TCP_SERVER_TYPES:
                listen = (parm[0], _int(parm[1]))
            elif emu and emu['transport'] == 'tcp':
                listen = (emu['tcp_bind'], emu['tcp_port'])
            if listen and listen[1] == cfg.get('tcp_port') and _binds_overlap(listen[0], cfg.get('tcp_bind')):
                errors.append(('tcp_port', 't2e_err_clash', (label,)))
        elif transport == 'pty' and emu and emu['transport'] == 'pty':
            if _same_path(emu['pty_link'], cfg.get('pty_link')):
                errors.append(('pty_link', 't2e_err_clash', (label,)))
        elif transport == 'serial':
            device = parm[0] if typ in SERIAL_TYPES else (emu['ser_dev'] if emu and emu['transport'] == 'serial'
                                                         else '')
            if _same_path(device, cfg.get('ser_dev')):
                errors.append(('ser_dev', 't2e_err_clash', (label,)))
    return errors


def pty_link_problem(link: str):
    """ E3: what would keep the PTY transport from making the link (transport.PtyTransport._make_link)?
    Text key or None. An existing link is replaced at start; missing folders are created. """
    link = str(link or '').strip()
    if not link:
        return None
    if os.path.lexists(link) and not os.path.islink(link):
        return 't2e_err_pty_exists'
    folder = os.path.dirname(os.path.abspath(link))
    while folder and not os.path.exists(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    if not os.path.isdir(folder) or not os.access(folder, os.W_OK | os.X_OK):
        return 't2e_err_pty_folder'
    return None


def plan_mycalls(mycalls, stat_cfgs: dict, radio_station_calls=()):
    """ -> (stations to create [call], StationCalls of the radio port, errors [(field, key, args)]).
    A call that is a station of another CLI type is refused (no second L2 on the same call). """
    errors = []
    create = []
    radio_calls = list(radio_station_calls or [])
    for call in mycalls:
        stat = (stat_cfgs or {}).get(call)
        if stat is None:
            create.append(call)
        elif stat.get('stat_parm_cli', '') != CLI_TYP_TNC:
            errors.append(('mycalls', 't2e_err_call_used', (call, stat.get('stat_parm_cli', ''))))
            continue
        if call not in radio_calls:
            radio_calls.append(call)
    return create, radio_calls, errors


def tnc_station_cfg(call: str, base: dict) -> dict:
    """ base: getNew_station_cfg() """
    cfg = dict(base)
    cfg.update(stat_parm_Call=call, stat_parm_Name='TNC2-EMU', stat_parm_cli=CLI_TYP_TNC)
    return cfg


def apply_mycalls(store, parm: dict, new_station_cfg, dry_run: bool = False) -> list:
    """ Creates the missing TNC stations and puts the calls on the radio port (store: POPT_CFG).
    dry_run: only the errors (before the port is saved). Calls removed from mycalls keep their stations
    (they may carry user settings); the user deletes them in the station settings. """
    radio = parm.get('radio_port', -1)
    if radio == INTERN_RADIO:
        # T11: the pair is created by create_intern_pair() before the real run; here only the check
        if not dry_run:
            return [('radio_port', 't2e_err_radio', ())]
        if plan_intern_pair(store.get_port_CFGs()) is None:
            return [('radio_port', 't2e_err_no_free_port', ())]
        return plan_mycalls(parm.get('mycalls', []), store.get_stat_CFGs())[2]
    radio_cfg = store.get_port_CFG_fm_id(radio) if radio is not None and radio >= 0 else {}
    if not radio_cfg:
        return [('radio_port', 't2e_err_radio', ())]
    create, radio_calls, errors = plan_mycalls(parm.get('mycalls', []), store.get_stat_CFGs(),
                                               radio_cfg.get('parm_StationCalls', []))
    if errors or dry_run:
        return errors
    for call in create:
        store.set_stat_CFG_fm_conf(tnc_station_cfg(call, new_station_cfg()))
    if radio_calls != list(radio_cfg.get('parm_StationCalls', [])):
        radio_cfg = dict(radio_cfg)
        radio_cfg['parm_StationCalls'] = radio_calls
        store.set_port_CFG_fm_id(radio, radio_cfg)
    return []


# ------------------------------------------------------------------ T11: internal port pair
def plan_intern_pair(port_cfgs: dict, max_ports: int = None):
    """ Two free port numbers (A = PoPT side, B = radio port of the emulator), or None """
    if max_ports is None:
        from cfg.constant import MAX_PORTS as max_ports
    free = [port_id for port_id in range(max_ports) if port_id not in (port_cfgs or {})]
    return (free[0], free[1]) if len(free) >= 2 else None


def intern_pair_cfgs(ids, emu_id: int, new_port_cfg, stat_cfgs: dict, names=('', '')) -> dict:
    """ {port_id: config} of a new INTERN pair. A carries the PoPT stations (not the TNC ones),
    B gets the client calls later (apply_mycalls). new_port_cfg: getNew_port_cfg """
    a_id, b_id = ids
    popt_calls = [call for call, cfg in sorted((stat_cfgs or {}).items())
                  if (cfg or {}).get('stat_parm_cli', '') != CLI_TYP_TNC]
    out = {}
    for port_id, peer, name, calls in ((a_id, b_id, names[0], popt_calls), (b_id, a_id, names[1], [])):
        cfg = dict(new_port_cfg())
        cfg.update(parm_PortNr=port_id, parm_PortTyp=INTERN_TYPE, parm_PortName=name or f'TNC {emu_id} intern',
                   parm_PortParm=('', 0), parm_intern_peer=peer, parm_StationCalls=list(calls),
                   parm_kiss_is_on=False, parm_baud=INTERN_BAUD)
        out[port_id] = cfg
    return out


def create_intern_pair(store, parm: dict, emu_id: int, new_port_cfg, names=('', '')):
    """ Saves a new INTERN pair and makes B the radio port of parm (parm_tnc2emu, changed in place).
    -> (a_id, b_id) or None when there are no two free port numbers. The emulator's own number is never one of
    them, also while the emulator is new and not stored yet (DIREWOLF-74: the port window saved the pair first, A
    took the emulator's number, the emulator's save then overwrote A - B was left alone with peer = the emulator,
    and the start of A reinit the emulator a second time) """
    ids = plan_intern_pair({**store.get_port_CFGs(), emu_id: {}})
    if ids is None:
        return None
    for port_id, cfg in intern_pair_cfgs(ids, emu_id, new_port_cfg, store.get_stat_CFGs(), names).items():
        store.set_port_CFG_fm_id(port_id, cfg)
    parm['radio_port'] = ids[1]
    return ids


# ------------------------------------------------------------------ console / wizard (R43 E5/E6)
class SetupResult:
    """ port_id: the new emulator port (None: nothing saved, see errors); intern_ids: (a, b) of a new INTERN pair;
    stations: callsigns created as PoPT stations (CLI TNC); cfg: the port config (also with dry_run). """
    __slots__ = ('port_id', 'intern_ids', 'stations', 'errors', 'notes', 'cfg')

    def __init__(self):
        self.port_id = None
        self.intern_ids = None
        self.stations = []
        self.errors = []
        self.notes = []
        self.cfg = {}

    @property
    def ok(self) -> bool:
        return not self.errors

    def __repr__(self):
        return f'SetupResult(port={self.port_id}, intern={self.intern_ids}, errors={self.errors}, notes={self.notes})'


def radio_ports(store) -> list:
    """ [(port_id, label)] the emulator can use as radio port: every port except virtual and mesh ports """
    out = []
    for port_id, cfg in sorted((store.get_port_CFGs() or {}).items()):
        if (cfg or {}).get('parm_PortTyp', '') not in NOT_RADIO_TYPES and (cfg or {}).get('parm_PortTyp'):
            out.append((port_id, port_label(port_id, cfg)))
    return out


def free_port_id(port_cfgs: dict, max_ports: int = None, skip=()):
    if max_ports is None:
        from cfg.constant import MAX_PORTS as max_ports
    for port_id in range(max_ports):
        if port_id not in (port_cfgs or {}) and port_id not in skip:
            return port_id
    return None


def free_tcp_port(port_cfgs: dict, start: int = TCP_FIRST) -> int:
    """ first TCP port from start that no PoPT port listens on (127.0.0.1) """
    probe = {'transport': 'tcp', 'tcp_bind': '127.0.0.1'}
    for port in range(start, 65536):
        probe['tcp_port'] = port
        if not clash_errors(probe, port_cfgs):
            return port
    return start


def _parm(radio, transport, address, calls, channels, start_mode, port_cfgs, notes, errors, ser_format='8N1',
          ser_rtscts=False):
    parm = {'transport': transport, 'radio_port': radio, 'mycalls': list(calls), 'channels': channels,
            'start_mode': start_mode}
    address = str(address or '').strip()
    if transport == 'tcp':
        port = _int(address) if address else free_tcp_port(port_cfgs)
        if port is None or not 1 <= port <= 65535:
            errors.append(('tcp_port', 't2e_err_range', (1, 65535)))
            port = 0
        elif not address:
            notes.append(('tcp_port', 't2e_note_tcp_port', (port,)))
        parm.update(tcp_port=port, tcp_bind='127.0.0.1')
    elif transport == 'pty':
        if not pty_available():
            errors.append(('transport', 't2e_hint_pty', ()))
        if address and not address.startswith('/'):
            errors.append(('pty_link', 't2e_err_pty_link', ()))
        elif address and pty_link_problem(address):
            errors.append(('pty_link', pty_link_problem(address), (address,)))
        elif not address:
            notes.append(('pty_link', 't2e_note_pty_nolink', ()))
        parm['pty_link'] = address
    elif transport == 'serial':
        device, _sep, baud = address.rpartition(':') if address.count(':') and address.rsplit(':', 1)[1].isdigit()             else (address, '', '')
        baud = _int(baud) if baud else 9600
        if not device:
            errors.append(('ser_dev', 't2e_err_ser_dev', ()))
        if baud not in SER_BAUDS:
            errors.append(('ser_baud', 't2e_err_baud', ()))
        fmt = str(ser_format or '8N1').strip().upper()
        try:
            parse_ser_format(fmt)
        except ValueError:
            errors.append(('ser_format', 't2e_err_ser_format', ()))
            fmt = '8N1'
        parm.update(ser_dev=device, ser_baud=baud if baud in SER_BAUDS else 9600, ser_format=fmt,
                    ser_rtscts=bool(ser_rtscts))
    else:
        errors.append(('transport', 't2e_err_transport', (', '.join(TRANSPORTS),)))
    return parm


def add_tnc2emu_port(store, radio_port, transport: str = 'tcp', address='', calls=(), name: str = '',
                     channels: int = 10, start_mode: str = 'terminal', port_id=None, dry_run: bool = False,
                     new_port_cfg=None, new_station_cfg=None, intern_names=('', ''), ser_format: str = '8N1',
                     ser_rtscts: bool = False) -> SetupResult:
    """ Checks like the port settings (validate, clashes E2, PTY link E3, calls of other stations) and, without
    errors and dry_run, stores the port, the TNC stations and an INTERN pair (radio_port 'intern').
    radio_port: port number or 'intern'. calls: client callsigns (empty: 'TNC2' behind an INTERN pair).
    ser_format ('8N1', '7E2' ...) and ser_rtscts only for transport 'serial' (R43 G3). """
    if new_port_cfg is None:
        from cfg.default_config import getNew_port_cfg as new_port_cfg
    if new_station_cfg is None:
        from cfg.default_config import getNew_station_cfg as new_station_cfg
    res = SetupResult()
    port_cfgs = dict(store.get_port_CFGs() or {})
    stat_cfgs = dict(store.get_stat_CFGs() or {})
    transport = str(transport or 'tcp').strip().lower()
    intern = str(radio_port).strip().lower() == 'intern'
    calls = [str(c).strip().upper() for c in (calls or ()) if str(c).strip()]
    if intern and not calls:
        calls = [INTERN_CALL]
    if start_mode not in START_MODES:
        res.errors.append(('start_mode', 't2e_err_start_mode', (', '.join(START_MODES),)))
        start_mode = 'terminal'
    own = port_id if port_id is not None else free_port_id(port_cfgs)
    if own is None:
        res.errors.append(('port', 't2e_err_no_free_port', ()))
        return res
    if intern:
        radio = INTERN_RADIO
        pair = plan_intern_pair({**port_cfgs, own: {}})
        if pair is None:
            res.errors.append(('radio_port', 't2e_err_no_free_port', ()))
        res.notes.append(('radio_port', 't2e_note_intern', ()))
    else:
        radio = _int(radio_port)
        if radio is None or radio == own or radio not in port_cfgs or                 (port_cfgs[radio] or {}).get('parm_PortTyp', '') in NOT_RADIO_TYPES:
            res.errors.append(('radio_port', 't2e_err_radio', ()))
            radio = -1
    parm = _parm(radio, transport, address, calls, channels, start_mode, port_cfgs, res.notes, res.errors,
                 ser_format, ser_rtscts)
    cfg = normalize_tnc2emu_cfg(parm)
    if intern:
        cfg['radio_port'] = INTERN_RADIO
    for field, text in validate_tnc2emu_cfg(cfg, whitelist_active=False):
        if field == 'mycalls':
            res.errors.append(('mycalls', 't2e_err_no_call', ()))
        elif field == 'channels':
            res.errors.append(('channels', 't2e_err_range', (1, 27)))
    if not res.errors:
        res.errors += clash_errors(cfg, port_cfgs, own)
    create, _radio_calls, call_errors = plan_mycalls(cfg['mycalls'], stat_cfgs)
    res.errors += call_errors
    res.stations = list(create)
    port_cfg = dict(new_port_cfg())
    port_cfg.update(parm_PortNr=own, parm_PortTyp=PORT_TYPE, parm_PortName=str(name or f'TNC2-EMU {own}')[:20],
                    parm_PortParm=('', 0), parm_kiss_is_on=False, parm_StationCalls=[], parm_tnc2emu=cfg)
    res.cfg = port_cfg
    if res.errors or dry_run:
        return res
    store.set_port_CFG_fm_id(own, port_cfg)         # first: the pair must not take this number
    if intern:
        res.intern_ids = create_intern_pair(store, cfg, own, new_port_cfg, intern_names)
        if res.intern_ids is None:
            res.errors.append(('radio_port', 't2e_err_no_free_port', ()))
            return res
        port_cfg['parm_tnc2emu'] = cfg                # radio_port is now B of the pair
        store.set_port_CFG_fm_id(own, port_cfg)
    errors = apply_mycalls(store, cfg, new_station_cfg)
    if errors:
        res.errors += errors
        return res
    res.port_id = own
    return res


def error_texts(items, lang: int = 1) -> list:
    """ [(field, key, args)] -> texts in the GUI language (lang: index as POPT_CFG.get_guiCFG_language()) """
    from fnc.str_fnc import get_strTab
    out = []
    for field, key, args in items or ():
        try:
            text = get_strTab(key, lang).format(*args)
        except (IndexError, KeyError, ValueError):
            text = key
        out.append(f'{field}: {text}')
    return out
