"""
NET/ROM node and its links without GUI (gap K1 of the Pi node audit, KOORDINATION 22.12.; fields agreed with
DEV-NetRom NETROM>PLAN-HEADLESS-1, dispatcher with DEV-Core CORE>PLAN-HEADLESS-19).

    python3 PoPT.py --node on                               # the only NODE station becomes the node call
    python3 PoPT.py --node on --node-call MD1NOD --node-alias PINODE
    python3 PoPT.py --node off
    python3 PoPT.py --node-link add MD2NOD,0                # NET/ROM neighbour on port 0, type N
    python3 PoPT.py --node-link add MD2NOD,1,I,192.0.2.10,10093   # INP neighbour on AXIP port 1
    python3 PoPT.py --node-link add MD3NOD,0,N- --node-qual 192   # THENET neighbour with a fixed quality
    python3 PoPT.py --node-link del MD2NOD,0
    (every call takes --dry-run: shows the change, stores nothing)

A config import never switches the node or a link on (cfg_transfer._routing_import_rules, also with --local);
the sysop at the console of this computer decides it here, like in the GUI (Routing settings) or with the node
CLI (LINKS +/-). Link types: the NET/ROM types of core.routing.config.LINK_TYPES without the local L/L+.
A fixed quality (routing.route_quality) only for N- links (THENET); PoPT measures the others itself.
An existing link (same call and port) is updated: type and AXIP address from the call, switched on; its other
settings (hidden, filters, info) stay. del removes the link of that call and port, whatever its type or digis
(DEV-NetRom NETROM>PLAN-HEADLESS-2: simpler at the console). AXIP without HOST,UDP_PORT: PoPT takes the address
from MH/UserDB (param_doc links.*.axip_ip); half an address cannot be given (CALL,PORT,TYPE,HOST,UDP_PORT).

Checked like the GUI before it stores: core.routing.config_check.validate() with ports, NODE stations and
virtual ports; only errors this change brings in refuse it (rc 2, nothing changed), warnings are shown.
Stored through POPT_CFG.set_routing_cfg (normalizes) and the main config file; takes effect with the next start.

Interface of the console tools (CORE>WEB-7): runs instead of PoPT under the instance lock, local only (this
module is imported by PoPT.py alone), check_writable/FileWatch, one audit line through
core.security.audit_file.audit_offline (by 'console'): service 'routing', call and port and type, never an
address. No Tk dependency, stdlib only (Python >= 3.8).
"""
import ipaddress
import re

from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK    = 0
EXIT_ERROR = 2

SWITCHES = ('on', 'off')
LINK_ACTIONS = ('add', 'del')
DEFAULT_LINK_TYPE = 'N'         # = core.routing.config.getNew_link_cfg()['typ'] (test)
QUAL_LINK_TYPE = 'N-'           # the only type with a fixed quality (THENET, NETROM>PLAN-HEADLESS-1 B)
AXIP_PORT_TYPE = 'AXIP'
SAVE_WAIT_S = 10
UDP_MIN, UDP_MAX = 1, 65535
LINK_HELP = 'CALL,PORT[,TYPE[,HOST,UDP_PORT]]'

AUDIT_NOT_WRITTEN = 'note: audit line not written (see log)'
_HOST_NAME = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*\Z')


class NodeSpecError(ValueError):
    """ wrong value of a --node/--node-link option; the text is the reason (English) """


# ---- helpers ------------------------------------------------------------------------------------------------
def _norm_call(value) -> str:
    call = str(value or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def _link_types() -> tuple:
    """ NET/ROM link types a console link may have (no local L/L+) """
    from core.routing.config import LINK_TYPES, LOCAL_LINK_TYPES
    return tuple(t for t in LINK_TYPES if t not in LOCAL_LINK_TYPES)


def own_calls(cfg, routing: dict) -> set:
    """ the node call and every own station call, exact SSID (SECURITY>PLAN-HEADLESS-8: never a link to them) """
    calls = {_norm_call(call) for call in dict(cfg.get_stat_CFGs())}
    calls.add(_norm_call(routing.get('node_call', '')))
    calls.discard('')
    return calls


def check_host(host) -> str:
    """ '' if host may be the AXIP address of a neighbour (one host: IP or host name), else the reason """
    host = str(host or '').strip()
    if not host:
        return 'host is empty'
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not _HOST_NAME.match(host) or host.replace('.', '').isdigit():
            return f"'{host}' is no IP address or host name"
        return ''
    if ip.is_unspecified:
        return f"'{host}' is a wildcard address, not a host"
    if ip.is_multicast:
        return f"'{host}' is a multicast address"
    if ip.version == 4 and int(ip) == 0xFFFFFFFF:
        return f"'{host}' is the broadcast address"
    return ''


def parse_link(spec, action='add') -> dict:
    """ 'CALL,PORT[,TYPE[,HOST,UDP_PORT]]' -> {call, port_id, typ, axip_ip, axip_port}; del: CALL,PORT only.
        Raises NodeSpecError """
    from ax25.ax25_netrom.codec import is_valid_call
    parts = [p.strip() for p in str(spec or '').split(',')]
    if action == 'del' and len(parts) != 2:
        raise NodeSpecError(f"--node-link del: expected CALL,PORT, got '{spec}'")
    if len(parts) not in (2, 3, 5):
        raise NodeSpecError(f"--node-link: expected {LINK_HELP}, got '{spec}'")
    call = _norm_call(parts[0])
    if not call or not is_valid_call(call):
        raise NodeSpecError(f"'{parts[0]}' is no valid call")
    try:
        port_id = int(parts[1])
    except ValueError:
        raise NodeSpecError(f"port '{parts[1]}' is not a number")
    if port_id < 0:
        raise NodeSpecError(f"port '{parts[1]}' is not a port number")
    typ = parts[2].upper() if len(parts) >= 3 and parts[2] else DEFAULT_LINK_TYPE
    if typ not in _link_types():
        raise NodeSpecError(f"link type '{parts[2]}': expected one of {', '.join(_link_types())} "
                            f"(L/L+ are local stations, not links)")
    axip_ip, axip_port = '', 0
    if len(parts) == 5:
        error = check_host(parts[3])
        if error:
            raise NodeSpecError(error)
        try:
            axip_port = int(parts[4])
        except ValueError:
            raise NodeSpecError(f"UDP port '{parts[4]}' is not a number")
        if not UDP_MIN <= axip_port <= UDP_MAX:
            raise NodeSpecError(f'UDP port must be {UDP_MIN}-{UDP_MAX}')
        axip_ip = parts[3]
    return dict(call=call, port_id=port_id, typ=typ, axip_ip=axip_ip, axip_port=axip_port)


def parse_qual(qual) -> int:
    from core.routing.config import ROUTE_QUALITY_RANGE
    low, high = ROUTE_QUALITY_RANGE
    try:
        value = int(str(qual).strip())
    except ValueError:
        raise NodeSpecError(f"--node-qual '{qual}' is not a number")
    if not low <= value <= high:
        raise NodeSpecError(f'--node-qual must be {low}-{high}')
    return value


def _problem_text(problem) -> str:
    from fnc.str_fnc import get_strTab
    # console answers are English like the node CLI: column 1 of the string table (core/routing/admin.py)
    return f'{problem.where}: {problem.text(lambda k: get_strTab(k, 1, warning=False))}'


def check_change(cfg, old: dict, new: dict, node_call: str = ''):
    """ -> (new errors [text], new warnings [text]) of the change old -> new, checked like the GUI """
    from core.routing import config as rc
    from core.routing.config_check import validate, ERROR
    port_cfgs = cfg.get_port_CFGs()
    ports = {int(p) for p in port_cfgs}
    kwargs = dict(ports=ports, node_stations=rc.get_node_stations(cfg),
                  virtual_ports=rc.virtual_port_ids(port_cfgs))
    if node_call:
        kwargs['node_ports'] = rc.get_station_ports(cfg, node_call)
    before = {(p.level, p.where, p.key) for p in validate(old, **kwargs)}
    after = [p for p in validate(new, **kwargs) if (p.level, p.where, p.key) not in before]
    return ([_problem_text(p) for p in after if p.level == ERROR],
            [_problem_text(p) for p in after if p.level != ERROR])


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline; None if missing """
    try:
        from core.security import audit_file
    except ImportError:
        return None
    return getattr(audit_file, 'audit_offline', None)


def _audit(action: str, call: str, out, **detail) -> bool:
    """ Never raises, never stops the change; False -> one note on the console. No addresses in detail. """
    fnc = _audit_fnc()
    ok = False
    try:
        if fnc is not None:
            ok = bool(fnc('routing', action, call=call, by='console', **detail))
    except Exception as ex:     # noqa: the audit never stops the change
        logger.warning(f"Console-Node: audit line not written ({type(ex).__name__})")
    if not ok:
        if fnc is None:
            logger.error(f"Console-Node: no audit archive (core.security.audit_file missing): routing {action}")
        out(AUDIT_NOT_WRITTEN)
    return ok


def _store(cfg, new: dict, out, what: str) -> int:
    error = check_writable()
    if error:
        out(f'{what}: {error}')
        return EXIT_ERROR
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file])
    cfg.set_routing_cfg(new)
    cfg.save_MAIN_CFG_to_file()
    flushed = cfg.flush_saves(SAVE_WAIT_S)
    if not flushed or watch.not_written():
        out(f'{what}: {main_file} not written (see log)')
        return EXIT_ERROR
    return EXIT_OK


def _show_change(old: dict, new: dict, out):
    from core.routing.config_check import diff_configs
    for path in diff_configs(old, new):
        out(f'  changes: routing.{path}')


# ---- --node on|off ------------------------------------------------------------------------------------------
def run_node(cfg, switch: str, call=None, alias=None, dry_run=False, out=print) -> int:
    """ --node on|off [--node-call CALL] [--node-alias ALIAS] [--dry-run]: 0 ok, 2 error (nothing changed) """
    from core.routing import config as rc
    if switch not in SWITCHES:
        out(f"--node: unknown switch '{switch}' ({'/'.join(SWITCHES)})")
        return EXIT_ERROR
    old = rc.normalize_routing_cfg(cfg.get_routing_cfg())
    new = rc.copy_cfg(old)
    new['enabled'] = switch == 'on'
    if alias is not None:
        clean = rc.norm_alias(alias)
        if not clean or clean != str(alias).strip().upper():
            out(f"--node-alias '{alias}': up to 6 characters A-Z, 0-9, - or _; nothing changed")
            return EXIT_ERROR
        link_calls = {_norm_call(lk.get('call')) for lk in new.get('links', [])}
        if clean in link_calls:
            out(f"--node-alias '{clean}' is the call of a link; nothing changed")
            return EXIT_ERROR
        new['alias'] = clean
    nodes = rc.get_node_stations(cfg)
    if call is not None:
        wanted = _norm_call(call)
        if wanted not in nodes:
            out(f"--node-call {wanted}: no station with CLI NODE "
                f"({', '.join(nodes) if nodes else 'there is none: add one with --add-station CALL --cli NODE'}); "
                f"nothing changed")
            return EXIT_ERROR
        new['node_call'] = wanted
    elif switch == 'on':
        resolved = rc.resolve_node_call(cfg, new)
        if not resolved:
            if not nodes:
                out("--node on: no station with CLI NODE: add one with --add-station CALL --cli NODE "
                    "(or --setup --cli NODE); nothing changed")
            else:
                out(f"--node on: give the node call with --node-call ({', '.join(nodes)}); nothing changed")
            return EXIT_ERROR
        new['node_call'] = resolved
    errors, warnings = check_change(cfg, old, new, new.get('node_call', ''))
    if errors:
        for text in errors:
            out(f'--node: {text}')
        out('--node: nothing changed')
        return EXIT_ERROR
    for text in warnings:
        out(f'warning: {text}')
    node_call, node_alias = new.get('node_call', ''), new.get('alias', '')
    state = 'on' if new['enabled'] else 'off'
    if new == old:
        out(f"NET/ROM node already {state} ({node_call or 'no call'}{':' + node_alias if node_alias else ''}), "
            f"nothing changed")
        return EXIT_OK
    if dry_run:
        out(f"Dry run: NET/ROM node would be {state}: {node_call or 'no call'}"
            f"{' alias ' + node_alias if node_alias else ''}")
        _show_change(old, new, out)
        out('Dry run: nothing changed.')
        return EXIT_OK
    rc_store = _store(cfg, new, out, '--node')
    if rc_store:
        return rc_store
    logger.info(f"Console-Node: NET/ROM node {state} ({node_call})")
    _audit('node_on' if new['enabled'] else 'node_off', node_call, out, alias=node_alias)
    out(f"NET/ROM node {state}: {node_call}{' alias ' + node_alias if node_alias else ''} - takes effect with the "
        f"next PoPT start")
    if new['enabled'] and not any(lk.get('enabled', True) for lk in new.get('links', [])):
        out(f"note: no links yet: --node-link add {LINK_HELP}")
    return EXIT_OK


# ---- --node-link add|del ------------------------------------------------------------------------------------
def run_node_link(cfg, action: str, spec: str, qual=None, dry_run=False, out=print) -> int:
    """ --node-link add|del CALL,PORT[,TYPE[,HOST,UDP_PORT]] [--node-qual Q] [--dry-run]: 0 ok, 2 error """
    from core.routing import config as rc
    if action not in LINK_ACTIONS:
        out(f"--node-link: unknown action '{action}' ({'/'.join(LINK_ACTIONS)})")
        return EXIT_ERROR
    try:
        link = parse_link(spec, action)
        quality = parse_qual(qual) if qual is not None else None
    except NodeSpecError as ex:
        out(f'--node-link: {ex}, nothing changed')
        return EXIT_ERROR
    if quality is not None and (action != 'add' or link['typ'] != QUAL_LINK_TYPE):
        out(f"--node-qual only goes with --node-link add CALL,PORT,{QUAL_LINK_TYPE} (PoPT measures the quality of "
            f"the other types itself); nothing changed")
        return EXIT_ERROR
    port_cfg = cfg.get_port_CFGs().get(link['port_id'])
    if port_cfg is None and action == 'add':
        out(f"--node-link: port {link['port_id']} does not exist; nothing changed")
        return EXIT_ERROR
    is_axip = str((port_cfg or {}).get('parm_PortTyp', '')).upper() == AXIP_PORT_TYPE
    if link['axip_ip'] and not is_axip:
        out(f"--node-link: HOST,UDP_PORT only for an AXIP port (port {link['port_id']} is "
            f"{(port_cfg or {}).get('parm_PortTyp') or 'no AXIP port'}); nothing changed")
        return EXIT_ERROR
    old = rc.normalize_routing_cfg(cfg.get_routing_cfg())
    if action == 'add' and link['call'] in own_calls(cfg, old):
        # a link to itself loops, and over AXIP it ties the own call to a foreign address (SECURITY>PLAN-HEADLESS-8)
        out(f"--node-link: {link['call']} is an own call (node or station), not a neighbour; nothing changed")
        return EXIT_ERROR
    if action == 'add' and link['call'] == _norm_call(old.get('alias', '')):
        out(f"--node-link: {link['call']} is the node alias; nothing changed")
        return EXIT_ERROR
    new = rc.copy_cfg(old)
    links = new.setdefault('links', [])
    key = (link['call'], link['port_id'])
    found = next((lk for lk in links if (_norm_call(lk.get('call')), int(lk.get('port_id', 0))) == key), None)
    where = f"{link['call']} on port {link['port_id']}"
    if action == 'del':
        if found is None:
            out(f'--node-link del: no link {where}; nothing changed')
            return EXIT_ERROR
        links.remove(found)
        if not any(_norm_call(lk.get('call')) == link['call'] and lk.get('typ') == QUAL_LINK_TYPE for lk in links):
            new.setdefault('route_quality', {}).pop(link['call'], None)
        typ, verb, done = found.get('typ', DEFAULT_LINK_TYPE), 'link_del', 'removed'
    else:
        if found is None:
            entry = rc.normalize_link(dict(call=link['call'], typ=link['typ'], port_id=link['port_id'],
                                           axip_ip=link['axip_ip'], axip_port=link['axip_port'], enabled=True))
            links.append(entry)
            verb, done = 'link_add', 'added'
        else:
            found.update(typ=link['typ'], enabled=True)
            if is_axip and link['axip_ip']:
                found.update(axip_ip=link['axip_ip'], axip_port=link['axip_port'])
            verb, done = 'link_update', 'updated'
        if quality is not None:
            new.setdefault('route_quality', {})[link['call']] = quality
        typ = link['typ']
    errors, warnings = check_change(cfg, old, new, new.get('node_call', ''))
    if errors:
        for text in errors:
            out(f'--node-link: {text}')
        out('--node-link: nothing changed')
        return EXIT_ERROR
    for text in warnings:
        out(f'warning: {text}')
    if new == old:
        out(f'Link {where} ({typ}) is already set up and on, nothing changed')
        return EXIT_OK
    if dry_run:
        out(f'Dry run: link {where} ({typ}) would be {done}')
        _show_change(old, new, out)
        out('Dry run: nothing changed.')
        return EXIT_OK
    rc_store = _store(cfg, new, out, '--node-link')
    if rc_store:
        return rc_store
    logger.info(f"Console-Node: link {where} ({typ}) {done}")
    detail = dict(port=link['port_id'], typ=typ)
    if quality is not None:
        detail['qual'] = quality
    _audit(verb, link['call'], out, **detail)
    out(f"Link {where} ({typ}) {done} - takes effect with the next PoPT start")
    if action == 'add':
        if is_axip and not (found or {}).get('axip_ip') and not link['axip_ip']:
            out(f"note: port {link['port_id']} is an AXIP port: without HOST,UDP_PORT PoPT takes the neighbour's "
                f"address from MH/UserDB (AXIP address list)")
        if not new.get('enabled'):
            out('note: the NET/ROM node is off: switch it on with --node on')
    return EXIT_OK
