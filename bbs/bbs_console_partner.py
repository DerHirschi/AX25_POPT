"""
BBS forward partner without GUI (Lücken-Audit R42 H4, KOORDINATION>BBS-57).

    python3 PoPT.py --bbs-partner MD2BBS,0,192.0.2.10,10093   # partner on AXIP port 0: host, UDP port
    python3 PoPT.py --bbs-partner MD2BBS,1                    # partner on a radio port (no address)

A console tool: runs instead of PoPT and exits; stop PoPT first. Local only, never reachable over the air,
Telnet or the web (no CLI command: a remote sysop could redirect the forward to another host). It adds the
partner or changes the port/address of an existing one; every other field keeps its value (new partner:
the defaults of the partner tab, forward mode AUTO). The same checks as the partner tab (bbs_cfg_check), plus
rules for the address: no wildcard, broadcast or multicast address, no blanks or URL parts in a host name.
Every change goes into the audit archive (audit_offline 'bbs_partner'/'set'); no secret is involved.
The main config is written synchronously (save_MAIN_CFG_to_file) and checked by FileWatch: no flush_saves needed.

The option itself is wired in PoPT.py (DEV-Core); here only the logic. No Tk (not even gui/: its package
init loads matplotlib), stdlib only (Python >= 3.8). A new partner is built like partner_model.new_partner.
"""
import copy
import ipaddress
import logging
import re

from bbs import bbs_cfg_check as chk
from bbs.bbs_cfg_compat import factory_new_partner
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.default_config import getNew_BBS_FWD_cfg
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch
from fnc.str_fnc import get_strTab

PLACEHOLDER = 'NOCALL'         # the empty partner of the factory config (partner_model.PLACEHOLDER)
EXIT_OK = 0
EXIT_ERROR = 2

_HOST_NAME = re.compile(r'^(?=.{1,253}\Z)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
                        r'(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?\Z')


class PartnerSpecError(ValueError):
    pass


def check_host(host: str) -> str:
    """ '' if the AXIP host may be used, else the reason. An IP must be one host (no wildcard, broadcast,
        multicast); a name must be a plain DNS name (no blank, scheme, path or port). """
    host = str(host or '').strip()
    if not host:
        return 'host is empty'
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if not _HOST_NAME.match(host) or host.replace('.', '').isdigit():
            return f"'{host}' is no IP address or host name"
        return ''
    if ip.is_unspecified:
        return f"'{host}' is a wildcard address, not a host"
    if ip.is_multicast:
        return f"'{host}' is a multicast address"
    if ip.version == 4 and int(ip) == 0xFFFFFFFF:
        return f"'{host}' is the broadcast address"
    return ''


def parse_spec(spec: str) -> tuple:
    """ 'CALL,PORT[,HOST,UDP_PORT]' -> (call, port_id, host, udp_port or None). Raises PartnerSpecError """
    parts = [p.strip() for p in str(spec or '').split(',')]
    if len(parts) not in (2, 4):
        raise PartnerSpecError('expected CALL,PORT or CALL,PORT,HOST,UDP_PORT')
    call, err = chk.check_call(parts[0])
    if err or not call:
        raise PartnerSpecError(f"'{parts[0]}' is no call")
    if '-' in call:
        raise PartnerSpecError(f"'{parts[0]}': give the call without SSID (the partner key is the base call)")
    try:
        port_id = int(parts[1])
    except ValueError:
        raise PartnerSpecError(f"port '{parts[1]}' is not a number")
    if len(parts) == 2:
        return call, port_id, '', None
    error = check_host(parts[2])
    if error:
        raise PartnerSpecError(error)
    udp, err = chk.check_int(parts[3], 1, 65535)
    if err:
        raise PartnerSpecError(f"UDP port '{parts[3]}' must be 1..65535")
    return call, port_id, parts[2], udp


def _audit(user: str, call: str, port_id: int, axip: bool, new: bool) -> bool:
    """ audit line of the change. PoPT is not running, the engine's audit would be NullSecurity: the line goes to the
        audit archive directly (core.security.audit_file.audit_offline, like core/console_access). Never raises;
        False = not written (the change stays, the console says so). No address, no secret. """
    try:
        from core.security.audit_file import audit_offline
        return bool(audit_offline('bbs_partner', 'set', call=str(user or '')[:12], by='console', partner=call,
                                  port=port_id, axip=bool(axip), new=bool(new)))
    except Exception as ex:     # the audit never stops the change; one line in the log, the console tells the user
        log_throttled(logger, logging.WARNING, ('bbs_console_partner', 'audit', type(ex).__name__),
                      f"Console-BBS: audit line not written ({type(ex).__name__})")
        return False


def _console_user() -> str:
    try:
        import getpass
        return getpass.getuser()
    except Exception:       # no user database (container) or no environment: the audit keeps 'console' only
        return ''


def set_partner(cfg, spec: str, out=print) -> int:
    """ add or change one forward partner in the stored config. cfg: POPT_CFG (or a test double) """
    try:
        call, port_id, host, udp = parse_spec(spec)
    except PartnerSpecError as ex:
        out(f"Partner not set: {ex}")
        return EXIT_ERROR
    ports = chk.port_types(cfg)
    if port_id not in ports:
        out(f"Partner not set: port {port_id} does not exist (ports: {', '.join(str(p) for p in sorted(ports))})")
        return EXIT_ERROR
    is_axip = str(ports[port_id]).upper() in chk.AXIP_PORT_TYPES
    if is_axip and not host:
        out(f"Partner not set: port {port_id} is AXIP, give CALL,PORT,HOST,UDP_PORT")
        return EXIT_ERROR
    if host and not is_axip:
        out(f"Partner not set: port {port_id} is no AXIP port ({ports[port_id]}), give CALL,PORT only")
        return EXIT_ERROR
    old_cfg = cfg.get_BBS_cfg()
    new_cfg = copy.deepcopy(old_cfg)
    partners = new_cfg.setdefault('fwd_bbs_cfg', {})
    partners.pop(PLACEHOLDER, None)
    new_partner = not isinstance(partners.get(call), dict)
    if new_partner:
        entry = dict(getNew_BBS_FWD_cfg())
        for field in chk.RUNTIME_PARTNER_FIELDS:
            entry.pop(field, None)
        entry.update(dest_call=call, fwd_mode='AUTO')
        factory_new_partner(entry)      # K1 (bbs_forward.md 3.23): a new partner gets the new keys written
    else:
        entry = dict(getNew_BBS_FWD_cfg())
        entry.update(copy.deepcopy(partners[call]))
    entry['port_id'] = port_id
    if is_axip:
        entry['axip_add'] = (host, udp)
    own = list(cfg.get_stat_CFG_keys()) + [str(old_cfg.get('user', '') or '')]
    errors, warns = chk.check_partner(call, entry, ports, own_calls=own, own_ports=chk.own_axip_ports(cfg))
    if errors:
        for field, key, value in errors:
            out(f"Partner not set: {call}.{field}: {key} ({value})")
        return EXIT_ERROR
    partners[call] = entry
    error = check_writable()
    if error:
        out(f"Partner not set: {error}")
        return EXIT_ERROR
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file], cfg)       # the same bytes already: done (S4, KOORDINATION>CORE-249)
    cfg.set_BBS_cfg(new_cfg)
    cfg.save_MAIN_CFG_to_file()
    if watch.not_written():
        cfg.set_BBS_cfg(old_cfg)
        out(f"Partner not set: {main_file} not written (see log)")
        logger.error(f"Console-BBS: {main_file} not written")
        return EXIT_ERROR
    where = f"{host}:{udp}" if is_axip else 'radio'
    if watch.unchanged:             # it was so already: a success, nothing changed to audit
        out(f"Partner {call}: unchanged (port {port_id}, {where}).")
        return EXIT_OK
    if not _audit(_console_user(), call, port_id, is_axip, new_partner):
        out("Note: the audit line of this change could not be written (see log).")
    out(f"Partner {call} {'added' if new_partner else 'changed'}: port {port_id} ({where}). "
        f"The forward to it runs once PoPT is started and the forward is switched on.")
    for _field, key, value in warns:
        out(f"Warning: {get_strTab(key, 1).format(value)}")
    logger.info(f"Console-BBS: partner {call} {'added' if new_partner else 'changed'} (port {port_id})")
    return EXIT_OK


def run_bbs_partner(cfg, spec, out=print) -> int:
    """ entry for PoPT.py --bbs-partner """
    if not spec:
        out("Partner not set: give it as --bbs-partner CALL,PORT[,HOST,UDP_PORT]")
        return EXIT_ERROR
    return set_partner(cfg, spec, out=out)
