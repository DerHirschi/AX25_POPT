"""
Settings tab "Web" (PRIO 21, B-0155, KOORDINATION>GUI-75): Tk-free model.

Fields, labels, help texts, ranges and units come from the central schema cfg/schema/web.py
(DEV-Config); values and defaults from cfg/web_cfg.py. This module only turns the config into a
form (strings and bools for the widgets) and back, with error list and hints.

The whole section is local only (WEB>PRP-1): this tab is the only place that writes it.
allow_plain (N51): off by default; switching it on for the System-Web needs a confirmation
(needs_confirm) and shows a lasting warning (plain_warning).
"""
import copy
import ipaddress
import re

from cfg.schema.web import ENTRIES, GROUPS
from cfg.string_tab_web_schema_tr import text as schema_text
from cfg.web_cfg import AREAS, LOOPBACK_HOST, MAX_ALLOWED_HOSTS, normalize_web_cfg

LOOPBACK_NAMES = ('localhost',)
# R73 RE-DOLLAR: \Z, not '$' (it takes a trailing '\n')
_HOSTNAME = re.compile(r'^(?=.{1,253}\Z)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}'
                       r'[A-Za-z0-9])?)*\Z')
_HOST_PORT = re.compile(r'^(?P<name>[^:\s]+)(:(?P<port>\d{1,5}))?\Z')


def text_of(pair, lang: int) -> str:
    """ (DE, EN) of the schema in language lang: DE 0, EN 1, the other 9 from cfg/string_tab_web_schema_tr (R78 B7) """
    return schema_text(pair, lang)


def fields(area: str) -> list:
    """ Schema entries of one area in schema order; 'key' added (last part of the path). """
    ret = []
    for entry in ENTRIES:
        if entry['group'] == f'web.{area}':
            item = dict(entry)
            item['key'] = entry['path'].rsplit('.', 1)[1]
            ret.append(item)
    return ret


def area_title(area: str, lang: int) -> str:
    return text_of(GROUPS[f'web.{area}'], lang)


# ---------------------------------------------------------------------- cfg <-> form
def _fmt(value, typ: str):
    if typ == 'bool':
        return bool(value)
    if typ == 'list':
        return ', '.join(value or [])
    if typ == 'float':
        value = float(value)
        return str(int(value)) if value.is_integer() else str(value)
    return str(value)


def form_from_cfg(web_cfg: dict) -> dict:
    """ {area: {key: str or bool}} for the widgets. """
    cfg = normalize_web_cfg(web_cfg)
    return {area: {f['key']: _fmt(cfg[area].get(f['key']), f['type']) for f in fields(area)} for area in AREAS}


def is_loopback(host: str) -> bool:
    host = (host or '').strip().lower()
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def valid_host(host: str) -> bool:
    host = (host or '').strip()
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(_HOSTNAME.match(host))


def parse_hosts(text: str):
    """ 'a, b:8080 c' -> (['a', 'b:8080', 'c'], bad entries). """
    good, bad = [], []
    for item in re.split(r'[,\s]+', text or ''):
        item = item.strip().lower()
        if not item:
            continue
        match = _HOST_PORT.match(item)
        if match and valid_host(match.group('name')) and (match.group('port') is None or
                                                          1 <= int(match.group('port')) <= 65535):
            if item not in good:
                good.append(item)
        else:
            bad.append(item)
    return good, bad


def _parse(field: dict, value, label: str, errors: list):
    """ One form value -> config value; None (and an error) if it does not fit. """
    typ = field['type']
    if typ == 'bool':
        return bool(value)
    text = str(value).strip()
    if typ in ('int', 'float'):
        try:
            number = int(text) if typ == 'int' else float(text.replace(',', '.'))
        except ValueError:
            errors.append((field['path'], 'web_err_number', (label,)))
            return None
        lo, hi = field['range'] or (None, None)
        if lo is not None and not lo <= number <= hi:
            errors.append((field['path'], 'web_err_range', (label, _fmt(lo, typ), _fmt(hi, typ))))
            return None
        return number
    if typ == 'host':
        if not valid_host(text):
            errors.append((field['path'], 'web_err_host', (label,)))
            return None
        return text
    if typ == 'list':
        hosts, bad = parse_hosts(text)
        if bad:
            errors.append((field['path'], 'web_err_hosts', (label, ', '.join(bad))))
            return None
        if len(hosts) > MAX_ALLOWED_HOSTS:
            errors.append((field['path'], 'web_err_hosts_many', (label, MAX_ALLOWED_HOSTS)))
            return None
        return hosts
    if typ == 'choice':
        values = [c[0] for c in field['choices']]
        return text if text in values else values[0]  # read-only box: anything else is the safe first value
    return text                                     # path, str


def collect(web_cfg: dict, form: dict, lang: int = 1):
    """ (new config, errors). Unknown keys of the old config are kept. errors: (path, string key, args). """
    new = copy.deepcopy(normalize_web_cfg(web_cfg))
    errors = []
    for area in AREAS:
        values = form.get(area, {})
        for field in fields(area):
            if field['key'] not in values:
                continue
            value = _parse(field, values[field['key']], f"{area_title(area, lang)}: {text_of(field['label'], lang)}",
                           errors)
            if value is not None:
                new[area][field['key']] = value
        if bool(new[area].get('tls_cert')) != bool(new[area].get('tls_key')):
            errors.append((f'web.{area}.tls_key', 'web_err_tls_pair', (area_title(area, lang),)))
    return normalize_web_cfg(new), errors


def has_changes(web_cfg: dict, form: dict) -> bool:
    new, errors = collect(web_cfg, form)
    return bool(errors) or new != normalize_web_cfg(web_cfg)


# ---------------------------------------------------------------------- allow_plain / hints
def needs_confirm(area: str, was_on: bool, now_on: bool) -> bool:
    """ Switching allow_plain on for the System-Web asks first (N51). """
    return area == 'sys' and now_on and not was_on


def choice_names(field: dict, lang: int) -> list:
    """ [(value, shown name), ...] of a choice field. """
    return [(value, text_of(names, lang)) for value, names in field['choices']]


def needs_choice_confirm(key: str, old: str, new: str) -> bool:
    """ web.bbs.map_tiles 'fetch' makes this computer ask the tile server (PRIO 66 K3): asked first. W3-2:
    web.sys.net wider (off -> home -> public) too """
    if key == 'net':
        order = ('off', 'home', 'public')
        return new in order and (old not in order or order.index(new) > order.index(old))
    return key == 'map_tiles' and new == 'fetch' and old != 'fetch'


MAP_OFFLINE_MODES = ('folder', 'mbtiles')


def _map_source_name(mode: str, lang: int) -> str:
    what = (('Ordner data/map_tiles_web', 'folder data/map_tiles_web') if mode == 'folder'
            else ('Datei data/map_tiles_web.mbtiles', 'file data/map_tiles_web.mbtiles'))
    return text_of(what, lang)


def map_source_unchecked(mode: str, lang: int):
    """ (tag, text) while the core is not there to look at the offline source (CONFIG-95 F5) """
    return 'wait', text_of(('{} ungeprüft (ohne Verbindung zum Kern).', '{} not checked (no connection to the core).'),
                           lang).format(_map_source_name(mode, lang))


def map_source_hint(mode: str, lang: int, info_fn=None):
    """ PRIO 66 O2: (tag, text) under web.bbs.map_tiles for an offline source ('folder', 'mbtiles'): is it there,
    readable, which zoom levels; None for the other modes. info_fn(mode): the answer of the core's map.tile_source
    (core/map/map_ui_port.py, CONFIG-95 F5) or None. """
    if mode not in MAP_OFFLINE_MODES:
        return None
    try:
        info = info_fn(mode) if info_fn is not None else None
    except Exception:           # noqa: BLE001 - a hint only
        info = None
    name = _map_source_name(mode, lang)
    if not info or not info.get('exists'):
        return 'wait', text_of(('{} fehlt - die Karte zeigt nur das Gitter.',
                                '{} missing - the map shows the grid only.'), lang).format(name)
    zoom = info.get('zoom')
    if not info.get('usable'):
        text = (('{} nicht lesbar - die Karte zeigt nur das Gitter.', '{} not readable - the map shows the grid only.')
                if mode == 'mbtiles' else
                ('{} ohne Zoomordner - die Karte zeigt nur das Gitter.', '{} without zoom folders - grid only.'))
        return 'down', text_of(text, lang).format(name)
    if zoom is None:
        return 'up', text_of(('{} gefunden.', '{} found.'), lang).format(name)
    return 'up', text_of(('{} gefunden, Zoom {}-{}.', '{} found, zoom {}-{}.'), lang).format(name, zoom[0], zoom[1])


def _form_tls(form_area: dict) -> bool:
    return bool(str(form_area.get('tls_cert', '')).strip()) and bool(str(form_area.get('tls_key', '')).strip())


def _form_loopback(form_area: dict) -> bool:
    return is_loopback(str(form_area.get('host', '')).strip() or LOOPBACK_HOST)


def sys_net_warning(form_area: dict, lang: int):
    """ PRIO 100 W3-2: the red warning of System-Web under 'From the network' - (tag, text) or None: without TLS
    outside loopback with the switch on ('public': the second one is the start hint, start_hint) """
    from fnc.str_fnc import get_strTab
    net = form_area.get('net')
    if net not in ('home', 'public') or _form_tls(form_area) or _form_loopback(form_area) \
            or form_area.get('behind_proxy'):          # W3-3: TLS at the proxy
        return None
    return 'down', get_strTab('web_sys_net_plain', lang)


def plain_warning(area: str, form_area: dict, lang: int):
    """ Lasting warning next to the switch while allow_plain is on: (tag, text) or None. System-Web (W3-2): the
    warning of web.sys.net (allow_plain has no effect there) """
    if area == 'sys':
        return sys_net_warning(form_area, lang)
    if not form_area.get('allow_plain'):
        return None
    help_txt = next(f['help'] for f in fields(area) if f['key'] == 'allow_plain')
    return ('down' if area == 'sys' else 'wait'), text_of(help_txt, lang)


def start_hint(form_area: dict):
    """ (tag, string key) about whether the listener can start as entered, or None. Mirrors the rule of
    cfg/web_cfg.py (outside loopback only with TLS or allow_plain); the real check stays with DEV-Web. """
    if not form_area.get('enabled'):
        return None
    host = str(form_area.get('host', '')).strip() or LOOPBACK_HOST
    tls = _form_tls(form_area)
    if is_loopback(host):
        return 'up', 'web_hint_local'
    if 'net' in form_area:          # System-Web (W3-2): outside loopback only with web.sys.net
        if form_area.get('net') not in ('home', 'public'):
            return 'down', 'web_hint_sys_net'
        if tls or form_area.get('behind_proxy'):      # W3-3: TLS at the reverse proxy (the listener insists)
            return 'up', 'web_hint_tls'
        # public without TLS: the second red warning (WEB-74: in the start line, no extra row)
        return 'down', ('web_sys_net_public' if form_area.get('net') == 'public' else 'web_hint_plain')
    if tls:
        return 'up', 'web_hint_tls'
    if form_area.get('allow_plain'):
        return 'wait', 'web_hint_plain'
    return 'down', 'web_hint_needs_tls'


# ---------------------------------------------------------------------- running state (KOORDINATION>WEB-7)
# System-Web stage A runs on this computer only (web/service.py SYS_STAGE_A): these fields have no effect
# there and are greyed out with a note (gap audit R42 A29); the service ignores and clears old values
SYS_STAGE_A_FIXED = ('behind_proxy', 'allowed_hosts')      # = service.SYS_STAGE_A_IGNORED (W3-1: TLS is free)
SYS_NET_FIXED = ()                  # W3-3: with the net on behind_proxy is free too (service: none ignored)
SYS_NO_EFFECT = ('allow_plain',)    # W3-2: web.sys.net decides System-Web outside loopback, allow_plain does not


def sys_fixed(form_area: dict) -> tuple:
    """ the System-Web fields greyed out now: with web.sys.net on allowed_hosts and behind_proxy are free """
    on = (form_area or {}).get('net') in ('home', 'public')
    return (SYS_NET_FIXED if on else SYS_STAGE_A_FIXED) + SYS_NO_EFFECT


def gui_tls_files(web_cfg) -> tuple:
    """ (tls_cert, tls_key) of the remote GUI listener (web_cfg['gui'], the web config as the page read it
    through its cfg_view - never POPT_CFG here, test_ui_port_arch_s2), ('', '') if not set or not readable -
    PRIO 100 W3-1: System-Web may take the same files (sketch §12.4) """
    try:
        gui = (web_cfg or {}).get('gui') or {}
        cert, key = str(gui.get('tls_cert') or '').strip(), str(gui.get('tls_key') or '').strip()
    except Exception:       # noqa: BLE001 - nothing to take
        return '', ''
    if '***' in cert or '***' in key:       # a redacted value of the net: never as a path
        return '', ''
    return cert, key


def sys_stage_a() -> bool:
    """ True while the System-Web is stage A: loopback only, read only, every role sees the same (A27/A29) """
    try:
        from web.service import SYS_STAGE_A
    except ImportError:
        return False
    return SYS_STAGE_A is True


def sys_available() -> bool:
    """ False while the System-Web (W4) is not built: its switch is greyed out with a note. """
    try:
        from web.service import SYS_AVAILABLE
    except ImportError:
        return False
    return bool(SYS_AVAILABLE)


def run_state(area_status, enabled: bool):
    """ What the web server really does with one area: (tag, string key, argument) or None.
    area_status: one entry of web.service status() (None: the core has not started the web). """
    if area_status is None:
        return ('wait', 'web_run_noservice', '') if enabled else None
    if area_status.get('running'):
        address = area_status.get('address') or ('', '')
        host, port = address[0], address[1]
        return 'up', 'web_run_on', f'[{host}]:{port}' if ':' in str(host) else f'{host}:{port}'
    problem = area_status.get('problem')
    if problem in (None, '', 'off'):
        return None
    return 'down', 'web_run_problem', str(problem)


def plain_on_net(web_cfg: dict) -> list:
    """ Areas that listen outside loopback without TLS because allow_plain is on (warning on save). """
    cfg = normalize_web_cfg(web_cfg)
    form = form_from_cfg(cfg)
    return [area for area in AREAS if start_hint(form[area]) == ('wait', 'web_hint_plain')]
