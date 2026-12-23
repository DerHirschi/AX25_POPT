"""
Converse host links without GUI (gap K2 of the Pi node audit, R43; sketch approved by KOORDINATION 22.12.).

    python3 PoPT.py --converse-host on                                  # master switch of the host links
    python3 PoPT.py --converse-link add md2nod,MD2NOD-3,l2,0            # NAME,CALL,MODE[,PORT]: l2 needs a port
    python3 PoPT.py --converse-link add md3nod,MD3NOD,l4                # over NET/ROM
    python3 PoPT.py --converse-link add md4cvs,,tcp,192.0.2.20,3600     # TCP partner (call may be empty)
    python3 PoPT.py --converse-link add md5cvs,MD5CVS,accept,,192.0.2.30  # waits; may also come over TCP from there
    python3 PoPT.py --converse-link add md4cvs,MD4CVS,tcp,192.0.2.20,3600,0 --converse-fallback l2
    python3 PoPT.py --converse-link del md2nod
    python3 PoPT.py --converse-listen on --converse-bind 127.0.0.1 --converse-port 10093
    (every call takes --dry-run: shows the change, stores nothing)

A config import never switches host links on (cfg_transfer._converse_links_never_switched_on, also with --local):
the sysop at the console of this computer decides it here, like in the GUI (Converse settings).
Entries are built and checked with cfg/converse_cfg.normalize_host_link (an entry it would drop is refused with
the reason, never dropped silently); at most MAX_HOST_LINKS, names unique (add with a known name updates it).
Never a link to an own call (node call, own stations, the converse station; SECURITY>PLAN-HEADLESS-8), no
wildcard, multicast or broadcast address for a TCP partner. The TCP server (--converse-listen) follows the rules
of --web-host: 127.0.0.1 by default, no TCP port that another listener of the configuration uses. A change that
opens the server to the network (--converse-listen with a non-loopback bind, or --converse-host on with such a
listener set up) asks at the terminal or needs --yes (SECURITY>PLAN-HEADLESS-11); --dry-run never asks.

Interface of the console tools (CORE>WEB-7): runs instead of PoPT under the instance lock, local only (imported
by PoPT.py alone), check_writable/FileWatch, stored through POPT_CFG.set_converse_cfg and the main config file
(takes effect with the next start). Audit: service 'converse' through audit_offline (by 'console'); the address of
a partner never, the own bind address of the server like --web-host. No Tk, stdlib only (Python >= 3.8).
"""
import ipaddress
import sys

from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK    = 0
EXIT_ERROR = 2

SWITCHES = ('on', 'off')
LINK_ACTIONS = ('add', 'del')
FALLBACKS = ('l2', 'l4')
TELNET_TYPE = 'TELNET'
# no radio way: never a host link port, as the GUI offers it (gui radio_ports / cli LocalConverse; CONVERSE-1)
VIRTUAL_PORT_TYPES = ('TELNET', 'TNC2-EMU', 'INTERN')
SAVE_WAIT_S = 10
LINK_HELP = ('NAME,CALL,MODE[,PORT] (MODE l2|l4|accept), NAME,[CALL],accept,[PORT],HOST or '
             'NAME,[CALL],tcp,HOST,TCP_PORT[,PORT]')
AUDIT_NOT_WRITTEN = 'note: audit line not written (see log)'
NOTE_OPEN_BIND = ("note: the converse TCP server is reachable from the network: host links are not encrypted; "
                  "it accepts only configured partners from their address")
NOT_CONFIRMED = 'not confirmed, nothing changed'
NO_TERMINAL = 'this opens the converse TCP server to the network: without a terminal it needs --yes; nothing changed'
NOTE_TO_RADIO = "note: --converse-to-radio: lines of this internet partner go to radio links and radio users"


class ConverseSpecError(ValueError):
    """ wrong value of a --converse-* option; the text is the reason (English) """


def _cc():
    from cfg import converse_cfg
    return converse_cfg


def _norm_call(value) -> str:
    call = str(value or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def own_calls(cfg, converse: dict) -> set:
    """ node call, own stations and the converse station, exact SSID (SECURITY>PLAN-HEADLESS-8) """
    calls = {_norm_call(call) for call in dict(cfg.get_stat_CFGs())}
    try:
        calls.add(_norm_call((cfg.get_routing_cfg() or {}).get('node_call', '')))
    except AttributeError:
        pass                    # a config without routing (tests): stations and converse station still count
    calls.add(_norm_call(converse.get('station_call', '')))
    calls.discard('')
    return calls


def check_partner_addr(addr) -> str:
    """ '' if addr may be a TCP partner (one host), else the reason """
    clean = _cc().normalize_tcp_addr(addr)
    if not clean:
        return f"'{addr}' is no IP address or host name"
    try:
        ip = ipaddress.ip_address(clean)
    except ValueError:
        return ''
    if ip.is_unspecified:
        return f"'{addr}' is a wildcard address, not a host"
    if ip.is_multicast:
        return f"'{addr}' is a multicast address"
    if ip.version == 4 and int(ip) == 0xFFFFFFFF:
        return f"'{addr}' is the broadcast address"
    return ''


def _int(text, what, low, high) -> int:
    try:
        value = int(str(text).strip())
    except ValueError:
        raise ConverseSpecError(f"{what} '{text}' is not a number")
    if not low <= value <= high:
        raise ConverseSpecError(f'{what} must be {low}-{high}')
    return value


def parse_link(spec, via=None, fallback=None, to_radio=False) -> dict:
    """ --converse-link add value (+ extras) -> raw host_links entry (not normalized). Raises ConverseSpecError """
    parts = [p.strip() for p in str(spec or '').split(',')]
    if len(parts) < 3:
        raise ConverseSpecError(f"expected {LINK_HELP}, got '{spec}'")
    name, call, mode = parts[0].lower(), _norm_call(parts[1]), parts[2].lower()
    if mode not in _cc().LINK_MODES:
        raise ConverseSpecError(f"mode '{parts[2]}': expected one of {', '.join(_cc().LINK_MODES)}")
    raw = dict(name=name, call=call, mode=mode, port_id=-1, via=[], enabled=True)
    if mode == 'tcp':
        if len(parts) not in (5, 6):
            raise ConverseSpecError(f"tcp: expected NAME,[CALL],tcp,HOST,TCP_PORT[,PORT], got '{spec}'")
        error = check_partner_addr(parts[3])
        if error:
            raise ConverseSpecError(error)
        raw.update(addr=parts[3], tcp_port=_int(parts[4], 'TCP port', 1, 65535), to_radio=bool(to_radio))
        if len(parts) == 6:
            raw['port_id'] = _int(parts[5], 'port', 0, 10 ** 6)
        if fallback:
            if fallback not in FALLBACKS:
                raise ConverseSpecError(f"--converse-fallback '{fallback}': expected l2 or l4")
            if not call:
                raise ConverseSpecError('--converse-fallback needs the partner call')
            if fallback == 'l2' and len(parts) != 6:
                raise ConverseSpecError('--converse-fallback l2 needs the radio port as 6th value')
            raw['fallback'] = fallback
    elif mode == 'accept' and len(parts) == 5:
        # 'accept' with an address (CONVERSE-1 (1)): the partner may also come over TCP from there
        error = check_partner_addr(parts[4])
        if error:
            raise ConverseSpecError(error)
        if parts[3]:
            raw['port_id'] = _int(parts[3], 'port', 0, 10 ** 6)
        if fallback:
            raise ConverseSpecError('--converse-fallback only goes with mode tcp')
        raw.update(addr=parts[4], to_radio=bool(to_radio))
    else:
        if len(parts) > 4:
            raise ConverseSpecError(f"{mode}: expected NAME,CALL,{mode}[,PORT], got '{spec}'")
        if not call:
            raise ConverseSpecError(f'{mode}: the partner call is needed')
        if len(parts) == 4 and parts[3]:
            raw['port_id'] = _int(parts[3], 'port', 0, 10 ** 6)
        if mode == 'l2' and raw['port_id'] < 0:
            raise ConverseSpecError('l2: the radio port is needed (NAME,CALL,l2,PORT)')
        if fallback:
            raise ConverseSpecError('--converse-fallback only goes with mode tcp')
        if to_radio:
            raise ConverseSpecError('--converse-to-radio only goes with mode tcp (or accept with an address)')
    if via:
        if mode != 'l2' and raw.get('fallback') != 'l2':
            raise ConverseSpecError('--converse-via only goes with mode l2 (or tcp with --converse-fallback l2)')
        raw['via'] = [_norm_call(v) for v in str(via).split(',') if v.strip()]
    return raw


def _tcp_listener_clash(cfg, port: int) -> str:
    """ '' or what else of the configuration listens on this TCP port """
    for port_id, other in sorted(dict(cfg.get_port_CFGs()).items()):
        parm = tuple(other.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
        if other.get('parm_PortTyp') == TELNET_TYPE and parm[1] == port:
            return f'port {port_id} (Telnet) uses TCP port {port}'
    for getter, what in (('get_web_cfg', None), ('get_CFG_aprs_srv', 'the APRS server')):
        try:
            value = getattr(cfg, getter)() or {}
        except AttributeError:
            continue
        if what is None:
            for area, name in (('sys', 'System-Web'), ('bbs', 'BBS-Web')):
                if isinstance(value.get(area), dict) and value[area].get('port') == port:
                    return f'the {name} is set to TCP port {port}'
        elif value.get('port') == port:
            return f'{what} is set to TCP port {port}'
    return ''


def _is_loopback(addr) -> bool:
    return _cc().is_loopback(addr)


def _audit_fnc():
    try:
        from core.security import audit_file
    except ImportError:
        return None
    return getattr(audit_file, 'audit_offline', None)


def _audit(action: str, out, call: str = '', **detail) -> bool:
    """ Never raises, never stops the change; False -> one note on the console. No partner address. """
    fnc = _audit_fnc()
    ok = False
    try:
        if fnc is not None:
            ok = bool(fnc('converse', action, call=call, by='console', **detail))
    except Exception as ex:     # noqa: the audit never stops the change
        logger.warning(f"Console-Converse: audit line not written ({type(ex).__name__})")
    if not ok:
        if fnc is None:
            logger.error(f"Console-Converse: no audit archive (core.security.audit_file missing): converse {action}")
        out(AUDIT_NOT_WRITTEN)
    return ok


def _opens_network(old: dict, new: dict) -> bool:
    """ the change leaves a TCP server that runs (host links and listener on) or is switched on, on a
        non-loopback address, and that was not so before (SECURITY>PLAN-HEADLESS-11) """
    def open_server(c, need_host):
        return bool(c['tcp_listen'] and (c['host_enabled'] or not need_host) and not _is_loopback(c['tcp_bind']))
    if open_server(new, need_host=False) and (new['tcp_listen'], new['tcp_bind'], new['tcp_listen_port']) != \
            (old['tcp_listen'], old['tcp_bind'], old['tcp_listen_port']):
        return True                                     # --converse-listen on / other bind or port
    return open_server(new, need_host=True) and not open_server(old, need_host=True)   # --converse-host on


def _confirmed(old, new, yes, out, stdin, ask) -> bool:
    """ True unless the change opens the server to the network and nobody said yes (terminal or --yes) """
    if yes or not _opens_network(old, new):
        return True
    out(NOTE_OPEN_BIND)
    stream = stdin if stdin is not None else sys.stdin
    if not (hasattr(stream, 'isatty') and stream.isatty()):
        out(NO_TERMINAL)
        return False
    try:
        answer = ask(f"Open the converse TCP server on {new['tcp_bind']}:{new['tcp_listen_port']}? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        answer = ''
    if str(answer).strip().lower() in ('y', 'yes', 'j', 'ja'):
        return True
    out(NOT_CONFIRMED)
    return False


def _changes(old: dict, new: dict) -> list:
    keys = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
    return [f'  changes: converse.{key}' for key in keys]


def _store(cfg, new: dict, out, what: str) -> int:
    error = check_writable()
    if error:
        out(f'{what}: {error}')
        return EXIT_ERROR
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file])
    cfg.set_converse_cfg(new)
    cfg.save_MAIN_CFG_to_file()
    flushed = cfg.flush_saves(SAVE_WAIT_S)
    if not flushed or watch.not_written():
        out(f'{what}: {main_file} not written (see log)')
        return EXIT_ERROR
    return EXIT_OK


def _finish(cfg, old, new, dry_run, out, what, text) -> int:
    """ unchanged / dry run / store; -> rc (EXIT_OK also for 'unchanged') and None when stored """
    if new == old:
        out(f'{text}: already so, nothing changed')
        return EXIT_OK
    if dry_run:
        out(f'Dry run: {text}')
        for line in _changes(old, new):
            out(line)
        out('Dry run: nothing changed.')
        return EXIT_OK
    return _store(cfg, new, out, what)


# ---- --converse-host on|off ----------------------------------------------------------------------------------
def run_host(cfg, switch: str, dry_run=False, yes=False, out=print, stdin=None, ask=input) -> int:
    if switch not in SWITCHES:
        out(f"--converse-host: unknown switch '{switch}' ({'/'.join(SWITCHES)})")
        return EXIT_ERROR
    old = cfg.get_converse_cfg()
    new = _cc().normalize_converse_cfg(dict(old, host_enabled=switch == 'on'))
    text = f'converse host links {switch}'
    if new == old or dry_run:
        return _finish(cfg, old, new, dry_run, out, '--converse-host', text)
    if not _confirmed(old, new, yes, out, stdin, ask):
        return EXIT_ERROR
    rc = _finish(cfg, old, new, dry_run, out, '--converse-host', text)
    if rc:
        return rc
    logger.info(f'Console-Converse: host links {switch}')
    _audit('host_on' if new['host_enabled'] else 'host_off', out)
    out(f'Converse host links {switch} - takes effect with the next PoPT start')
    if new['host_enabled'] and new['tcp_listen'] and not _is_loopback(new['tcp_bind']) and yes:
        # the switch also starts the TCP server set up before (SECURITY>PLAN-HEADLESS-10 SOLL); asked: shown there
        out(NOTE_OPEN_BIND)
    if new['host_enabled'] and not any(link.get('enabled') for link in new['host_links']):
        out(f'note: no host link yet: --converse-link add {LINK_HELP}')
    return EXIT_OK


# ---- --converse-link add|del ---------------------------------------------------------------------------------
def run_link(cfg, action: str, spec: str, via=None, fallback=None, to_radio=False, dry_run=False,
             out=print) -> int:
    cc = _cc()
    if action not in LINK_ACTIONS:
        out(f"--converse-link: unknown action '{action}' ({'/'.join(LINK_ACTIONS)})")
        return EXIT_ERROR
    old = cfg.get_converse_cfg()
    links = [dict(link) for link in old['host_links']]
    if action == 'del':
        if via or fallback or to_radio:
            out('--converse-link del: only NAME, no other options')
            return EXIT_ERROR
        name = str(spec or '').strip().lower()
        kept = [link for link in links if link['name'] != name]
        if len(kept) == len(links):
            out(f"--converse-link del: no host link '{name}'; nothing changed")
            return EXIT_ERROR
        gone = next(link for link in links if link['name'] == name)
        new = cc.normalize_converse_cfg(dict(old, host_links=kept))
        verb, entry = 'link_del', gone
    else:
        try:
            raw = parse_link(spec, via=via, fallback=fallback, to_radio=to_radio)
        except ConverseSpecError as ex:
            out(f'--converse-link: {ex}, nothing changed')
            return EXIT_ERROR
        entry = cc.normalize_host_link(raw)
        if entry is None:
            out(f"--converse-link: the entry is not usable (name 1-15 of a-z 0-9 . -, calls like MD1ABC-3, at most "
                f"7 digis); nothing changed")
            return EXIT_ERROR
        if entry['call'] and entry['call'] in own_calls(cfg, old):
            out(f"--converse-link: {entry['call']} is an own call (node, station or converse station), not a "
                f"partner; nothing changed")
            return EXIT_ERROR
        if entry['port_id'] >= 0:
            port_cfg = dict(cfg.get_port_CFGs()).get(entry['port_id'])
            if port_cfg is None:
                out(f"--converse-link: port {entry['port_id']} does not exist; nothing changed")
                return EXIT_ERROR
            port_type = str(port_cfg.get('parm_PortTyp', '')).upper()
            if port_type in VIRTUAL_PORT_TYPES:
                out(f"--converse-link: port {entry['port_id']} is a {port_type} port, no radio port; nothing changed")
                return EXIT_ERROR
        index = next((i for i, link in enumerate(links) if link['name'] == entry['name']), None)
        if index is None:
            if len(links) >= cc.MAX_HOST_LINKS:
                out(f'--converse-link: already {cc.MAX_HOST_LINKS} host links (the most); nothing changed')
                return EXIT_ERROR
            links.append(entry)
            verb = 'link_add'
        else:
            links[index] = entry
            verb = 'link_update'
        new = cc.normalize_converse_cfg(dict(old, host_links=links))
    text = f"host link '{entry['name']}' ({entry['mode']}) " + {'link_add': 'added', 'link_update': 'updated',
                                                                 'link_del': 'removed'}[verb]
    if new == old or dry_run:
        return _finish(cfg, old, new, dry_run, out, '--converse-link', text)
    rc = _finish(cfg, old, new, dry_run, out, '--converse-link', text)
    if rc:
        return rc
    logger.info(f'Console-Converse: {text}')
    detail = dict(name=entry['name'], mode=entry['mode'], port=entry['port_id'])
    if entry.get('fallback'):
        detail['fallback'] = entry['fallback']
    if entry['mode'] == 'tcp' or entry.get('addr'):
        detail['to_radio'] = entry.get('to_radio') is True
    _audit(verb, out, call=entry['call'], **detail)
    out(f'Converse {text} - takes effect with the next PoPT start')
    if verb != 'link_del':
        if entry.get('to_radio'):
            out(NOTE_TO_RADIO)
        if not new['host_enabled']:
            out('note: the converse host links are off: switch them on with --converse-host on')
    return EXIT_OK


# ---- --converse-listen on|off --------------------------------------------------------------------------------
def run_listen(cfg, switch: str, bind=None, port=None, dry_run=False, yes=False, out=print, stdin=None,
               ask=input) -> int:
    cc = _cc()
    if switch not in SWITCHES:
        out(f"--converse-listen: unknown switch '{switch}' ({'/'.join(SWITCHES)})")
        return EXIT_ERROR
    old = cfg.get_converse_cfg()
    new = dict(old, tcp_listen=switch == 'on')
    if bind is not None:
        try:
            new['tcp_bind'] = str(ipaddress.ip_address(str(bind).strip().strip('[]')))
        except ValueError:
            out(f"--converse-bind '{bind}': give an IP address (127.0.0.1, 0.0.0.0, ::1); nothing changed")
            return EXIT_ERROR
    if port is not None:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            out('--converse-port: must be 1-65535, nothing changed')
            return EXIT_ERROR
        new['tcp_listen_port'] = port
    new = cc.normalize_converse_cfg(new)
    if new['tcp_listen']:
        clash = _tcp_listener_clash(cfg, new['tcp_listen_port'])
        if clash:
            out(f'--converse-listen: {clash}; nothing changed')
            return EXIT_ERROR
    text = f"converse TCP server {switch} ({new['tcp_bind']}:{new['tcp_listen_port']})"
    if new == old or dry_run:
        return _finish(cfg, old, new, dry_run, out, '--converse-listen', text)
    if not _confirmed(old, new, yes, out, stdin, ask):
        return EXIT_ERROR
    rc = _finish(cfg, old, new, dry_run, out, '--converse-listen', text)
    if rc:
        return rc
    logger.info(f'Console-Converse: {text}')
    _audit('listen_on' if new['tcp_listen'] else 'listen_off', out, host=new['tcp_bind'],
           port=new['tcp_listen_port'])
    out(f'Converse {text} - takes effect with the next PoPT start')
    if new['tcp_listen']:
        if not _is_loopback(new['tcp_bind']) and yes:
            out(NOTE_OPEN_BIND)                         # without --yes it came with the question
        if not new['host_enabled']:
            out('note: the server runs only with the host links on: --converse-host on')
        if not any(link['mode'] == 'tcp' or link.get('addr') for link in new['host_links']):
            out("note: no partner may come over TCP yet: add one with mode tcp (or accept with an address)")
    return EXIT_OK
