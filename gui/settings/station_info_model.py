"""
Settings dialog 'Station map (MAP): accesses' (P159, KOORDINATION>WEB-49 F3) - Tk-free model.

One row per configured access of this station (cfg/station_info_cfg.accesses: Telnet and AXIP ports, MCast, web,
FTP LAN, mail servers, APRS server, servers over the NET/ROM IP) with a tick 'public' and the public address. The
dialog sits behind a button on the page General (no tab of its own, no scrolling).

rows(cfg) reads the config view (POPT_CFG or the GUI's mirror, its reading methods); collect(form, stored) gives the
new station_info area and the rows with a refused address. Entries of accesses that no longer exist are kept as
they are (a port switched off for a while keeps its decision).
"""
from cfg.station_info_cfg import access_label, accesses, clean_addr, normalize_station_info_cfg

ROWS_MAX = 12                       # more would need a scroll bar (user rule: none); the rest is not shown


def _get(cfg, name, default):
    """ an area of the config view; default (None: no rows of it) when it is missing or unreadable """
    try:
        value = getattr(cfg, name)()
        return value if value is not None else default
    except Exception:       # noqa: BLE001 - one unreadable area gives no rows of its own
        return default


def rows(cfg) -> list:
    """ [{key, label, on, public, addr}] of the configured accesses, at most ROWS_MAX """
    routing = _get(cfg, 'get_routing_cfg', None)
    ip = routing.get('ip', {}) if isinstance(routing, dict) else {}
    found = accesses(_get(cfg, 'get_port_CFGs', None), _get(cfg, 'get_web_cfg', None), _get(cfg, 'get_ft_cfg', None),
                     _get(cfg, 'get_CFG_mail_srv', None), _get(cfg, 'get_CFG_aprs_srv', None),
                     ip.get('servers', {}) if isinstance(ip, dict) else {})
    stored = normalize_station_info_cfg(_get(cfg, 'get_station_info_cfg', {}))['access']
    out = []
    for key, on in found[:ROWS_MAX]:
        entry = stored.get(key, {})
        out.append(dict(key=key, label=access_label(key), on=bool(on), public=bool(entry.get('public')),
                        addr=entry.get('addr', '')))
    return out


def collect(form, stored) -> tuple:
    """ form: {key: (public, addr text)} -> (new station_info area, [keys whose address is refused]).
    Nothing is stored while a key is refused (the dialog shows it); an empty address is no error. """
    old = normalize_station_info_cfg(stored)
    access = dict(old['access'])
    errors = []
    for key, (public, text) in sorted(form.items()):
        text = str(text or '').strip()
        addr = clean_addr(text)
        if text and not addr:
            errors.append(key)
            continue
        access[key] = {'public': public is True, 'addr': addr}
    return normalize_station_info_cfg({'access': access}), errors


def changed(new, stored) -> bool:
    return normalize_station_info_cfg(new) != normalize_station_info_cfg(stored)
