"""
PRIO 105 R71 (gap audit, KOORDINATION): Routing > Configuration > IP, section 'Servers over NET/ROM IP' -
routing['ip']['servers'] and ['allowed_nets'] (core/routing/ip/ip_config.py, doc/protokolle/SERVER_NETROM_IP.md).
Saved with the draft over routing.config_apply (RoutingAdmin.apply_config), like the rest of the page.

    rows(port_cfgs, servers)            [(name, label)]: pop3, nntp, smtp, web.bbs, ftp, then telnet.<id> of every
                                        TELNET port (and a telnet.<id> of the config whose port is gone)
    telnet_name(port_cfgs, name)        the port name of telnet.<id> for its tooltip
    form_of(servers, names)             {name: (on, port text)}
    collect(servers, form)              (servers for the draft, [bad names]); an untouched server stays as stored
                                        (an unknown entry never written) - byte-identical draft
    nets_text(nets) / parse_nets(text)  'a.b.c.d/bits' list <-> text (blank or comma separated); bad parts listed

Tk-free, standard library only (Python >= 3.8).
"""
import re
from collections.abc import Mapping

from core.routing.ip.ip_config import ALLOWED_NETS_MAX, SERVER_TELNET, norm_net, server_name_ok

ORDER = ('pop3', 'nntp', 'smtp', 'web.bbs', 'ftp')   # the order of the window (KOORDINATION PRIO 105; ftp PRIO 145)
LABELS = {'pop3': 'POP3', 'nntp': 'NNTP', 'smtp': 'SMTP', 'web.bbs': 'Web-BBS', 'ftp': 'FTP'}
PORT_MAX = 65535
_SPLIT = re.compile(r'[\s,;]+')


def telnet_ports(port_cfgs) -> dict:
    """ {port id: name} of the TELNET ports of the config """
    out = {}
    if not isinstance(port_cfgs, Mapping):
        return out
    for port_id, cfg in port_cfgs.items():
        if isinstance(cfg, Mapping) and str(cfg.get('parm_PortTyp', '')).upper() == 'TELNET':
            try:
                out[int(port_id)] = str(cfg.get('parm_PortName', '') or '')
            except (TypeError, ValueError):
                continue        # a broken port id: not offered
    return out


def rows(port_cfgs, servers) -> list:
    out = [(name, LABELS[name]) for name in ORDER]
    telnet = telnet_ports(port_cfgs)
    for name in (servers or {}):
        m = SERVER_TELNET.match(str(name))
        if m and server_name_ok(name) and int(m.group(1)) not in telnet:
            telnet[int(m.group(1))] = ''         # in the config, its port is gone: still shown (not lost)
    for port_id in sorted(telnet):
        name = telnet[port_id]
        out.append((f'telnet.{port_id}', f'Telnet {port_id}'))     # its name in the tooltip (width, 1280x720)
    return out


def telnet_name(port_cfgs, name: str) -> str:
    """ the port name of telnet.<id> ('' for the other servers or a port that is gone) """
    m = SERVER_TELNET.match(str(name))
    return telnet_ports(port_cfgs).get(int(m.group(1)), '') if m else ''


def form_of(servers, names) -> dict:
    servers = servers if isinstance(servers, Mapping) else {}
    form = {}
    for name in names:
        entry = servers.get(name) if isinstance(servers.get(name), Mapping) else {}
        form[name] = (entry.get('on') is True, str(int(entry.get('port', 0) or 0)))
    return form


def _port(text):
    text = str(text).strip()
    if not text.isdigit() or int(text) > PORT_MAX:
        return None
    return int(text)


def collect(servers, form) -> tuple:
    servers = servers if isinstance(servers, Mapping) else {}
    result = {name: dict(entry) for name, entry in servers.items() if isinstance(entry, Mapping)}
    bad = []
    for name, (on, port_text) in form.items():
        port = _port(port_text)
        if port is None:
            bad.append(name)
            continue
        old = result.get(name)
        if old is not None and old.get('on') is (bool(on)) and int(old.get('port', 0) or 0) == port:
            continue                    # untouched: as stored
        if old is None and not on and port == 0:
            continue                    # never switched on, no port: not written
        # other keys of the entry (ax25, FILETRANSFER>CORE-5) stay: a port change never widens the way
        result[name] = dict(old or {}, on=bool(on), port=port)
    return result, bad


def nets_text(nets) -> str:
    return ', '.join(str(n) for n in nets or [])


def parse_nets(text) -> tuple:
    nets, bad = [], []
    for part in _SPLIT.split(str(text or '').strip()):
        if not part:
            continue
        net = norm_net(part) if '/' in part else ''
        if not net:
            bad.append(part)
        elif net not in nets:
            nets.append(net)
    if len(nets) > ALLOWED_NETS_MAX:
        bad.append(f'> {ALLOWED_NETS_MAX}')
    return nets, bad


__all__ = ['ORDER', 'LABELS', 'telnet_ports', 'telnet_name', 'rows', 'form_of', 'collect', 'nets_text', 'parse_nets']
