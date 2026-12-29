"""
Settings page "Remote GUI" (Lücken-Audit vor RC, KOORDINATION; plan PLAN_S3_FERN_GUI_LISTENER_SEITE.md of DEV-GUI):
Tk-free model of the listener 'gui' of the remote GUI (S3.1, web/gui_listener.py, section web, area gui of
cfg/web_cfg.py).

- The area may be missing in the stored section (normalize_web_cfg keeps it only once set): missing is shown as
  off with the defaults (normalize_web_area_cfg('gui', {})), and a save that changes nothing does not add it.
- Written only with set_web_cfg (the whole section web, local only: WEB>PRP-1, LOCAL_ONLY_SECTIONS); there is no
  allow_plain here (GUI_FORCED: always off for this listener).
- Another address than this computer only with TLS certificate and key: an error before saving (SECURITY>GUI-29 c,
  as the System-Web N51); the start check of the core stays the real one (web/web_cfg.start_problem).
- The role is no setting of the listener: every login has the role of its call (gui_role and the own password
  in the user DB, the System-Web entry) - the page names the way there and opens the user DB.
- Certificate and key are paths, never their content.
Tk-free (standard library and core.ui_port.plain), Python >= 3.8.
"""
from collections.abc import Mapping

from core.ui_port.plain import thaw

from cfg.web_cfg import GUI_AREA, GUI_RANGES, LOOPBACK_HOST, MAX_ALLOWED_HOSTS, RANGES, normalize_web_area_cfg
from gui.settings.web_model import is_loopback, parse_hosts, valid_host

# (key, type, string key of the label) in the order of the page; ranges from cfg/web_cfg.py
FIELDS = (
    ('enabled', 'bool', 'rgui_f_enabled'),
    ('host', 'host', 'rgui_f_host'),
    ('port', 'int', 'rgui_f_port'),
    ('tls_cert', 'path', 'rgui_f_tls_cert'),
    ('tls_key', 'path', 'rgui_f_tls_key'),
    ('allowed_hosts', 'list', 'rgui_f_hosts'),
    ('max_gui', 'int', 'rgui_f_max_gui'),
    ('max_unauth', 'int', 'rgui_f_max_unauth'),
    ('max_conn', 'int', 'rgui_f_max_conn'),            # R68 (KOORDINATION): connections of the listener
    ('max_conn_ip', 'int', 'rgui_f_max_conn_ip'),      # ... and of one client IP
    ('idle_s', 'int', 'rgui_f_idle_s'),
    ('max_s', 'int', 'rgui_f_max_s'),
    # S4 secret_read (R69, KOORDINATION): the password again before a remote admin sees secrets; off by default,
    # only here at the core's computer (the section web is local only)
    ('step_up', 'bool', 'rgui_f_step_up'),
    # S4 core_only (R70, SKIZZE_FERN_ADMIN_TRANSPORT 2.2): programs, files and paths of this computer for a remote
    # admin; off by default, switched on only here and asked first with a warning (rgui_confirm_remote_system)
    ('remote_system', 'bool', 'rgui_f_remote_system'),
    # N201 (user decision): secrets without TLS (home network listener, N199); off by default, switched only here,
    # asked first with a warning (rgui_confirm_secrets_plain); on the page in the row of remote_system (no new row)
    ('secrets_plain', 'bool', 'rgui_f_secrets_plain'),
    # KOORDINATION>GUI-276 / CORE-216 (user decision 29.12.): addresses in the remote GUI's error texts plain, also
    # without TLS; on by default (only exactly False is off, as the core reads it); changeable from the net too
    # (REMOTE_SYSTEM at the core). Only error texts - secrets in them stay '***' always
    ('error_addresses_plain', 'bool', 'rgui_f_err_addr'),
)
SWITCHES = ('step_up', 'remote_system', 'secrets_plain', 'error_addresses_plain')   # audited as gui_switch
DEFAULT_ON = ('error_addresses_plain',)     # missing (an older core's defaults): on, as the core reads it
KEYS = tuple(f[0] for f in FIELDS)
NEVER = ('allow_plain', 'behind_proxy')     # GUI_FORCED: not on this page


def field_range(key: str):
    return GUI_RANGES.get(key) or RANGES.get(key)


def area_of(web_cfg) -> dict:
    """ the gui area as the listener would read it; missing: off with the defaults """
    raw = web_cfg.get(GUI_AREA) if isinstance(web_cfg, Mapping) else None
    return normalize_web_area_cfg(GUI_AREA, thaw(raw) if isinstance(raw, Mapping) else {})


def form_from_cfg(web_cfg) -> dict:
    """ {key: str or bool} for the widgets """
    area = area_of(web_cfg)
    form = {}
    for key, typ, _label in FIELDS:
        value = area.get(key)
        if typ == 'bool':
            form[key] = value is not False if key in DEFAULT_ON else bool(value)
        elif typ == 'list':
            form[key] = ', '.join(value or [])
        else:
            form[key] = '' if value is None else str(value)
    return form


def _parse(key, typ, value, errors):
    if typ == 'bool':
        return bool(value)
    text = str(value).strip()
    if typ == 'int':
        try:
            number = int(text)
        except ValueError:
            errors.append((key, 'rgui_err_number', ()))
            return None
        lo, hi = field_range(key)
        if not lo <= number <= hi:
            errors.append((key, 'rgui_err_range', (lo, hi)))
            return None
        return number
    if typ == 'host':
        text = text or LOOPBACK_HOST
        if not valid_host(text):
            errors.append((key, 'rgui_err_host', ()))
            return None
        return text
    if typ == 'list':
        hosts, bad = parse_hosts(text)
        if bad:
            errors.append((key, 'rgui_err_hosts', (', '.join(bad),)))
            return None
        if len(hosts) > MAX_ALLOWED_HOSTS:
            errors.append((key, 'rgui_err_hosts_many', (MAX_ALLOWED_HOSTS,)))
            return None
        return hosts
    return text                         # path


def plain(form: dict) -> bool:
    """ N199: switched on for another address than this computer without certificate and key - it starts (home
    network, only private sources), the page warns in red (SECURITY>KOORDINATION-594 SOLL A, C) """
    if not form.get('enabled'):
        return False
    host = str(form.get('host', '')).strip() or LOOPBACK_HOST
    tls = bool(str(form.get('tls_cert', '')).strip()) and bool(str(form.get('tls_key', '')).strip())
    return not is_loopback(host) and not tls


def needs_tls(form: dict) -> bool:
    """ the start would refuse for want of TLS (SECURITY>GUI-29 c: the same rule as web_cfg.start_problem) - never
    since N199: without TLS the listener starts in the home network (plain() tells that case) """
    return False


def collect(web_cfg, form: dict):
    """ (new section web, errors). Only the gui area changes; a missing area stays missing while the form is the
    defaults. errors: (key, string key, args) """
    old = thaw(web_cfg) if isinstance(web_cfg, Mapping) else {}     # a copy; a frozen view too (GUI-2>GUI-46)
    area = area_of(old)
    errors = []
    for key, typ, _label in FIELDS:
        if key not in form:
            continue
        value = _parse(key, typ, form[key], errors)
        if value is not None:
            area[key] = value
    if int(area.get('max_conn_ip') or 0) > int(area.get('max_conn') or 0):
        errors.append(('max_conn_ip', 'rgui_err_conn_ip', ()))
    if bool(area.get('tls_cert')) != bool(area.get('tls_key')):
        errors.append(('tls_key', 'rgui_err_tls_pair', ()))
    area = normalize_web_area_cfg(GUI_AREA, area)
    if GUI_AREA not in old and area == area_of({}):
        return old, errors              # untouched: the section stays as it was (no gui key added)
    old[GUI_AREA] = area
    return old, errors


def has_changes(web_cfg, form: dict) -> bool:
    new, errors = collect(web_cfg, form)
    return bool(errors) or area_of(new) != area_of(web_cfg) or ((GUI_AREA in new) != (GUI_AREA in (web_cfg or {})))


def switched_on(web_cfg, new_cfg) -> bool:
    """ the save switches the listener on (or moves it while on): asked first """
    old, new = area_of(web_cfg), area_of(new_cfg)
    if not new.get('enabled'):
        return False
    return not old.get('enabled') or (old.get('host'), old.get('port')) != (new.get('host'), new.get('port'))


def remote_system_on(web_cfg, new_cfg) -> bool:
    """ the save switches gui.remote_system on: asked first with the warning """
    return area_of(new_cfg).get('remote_system') is True and area_of(web_cfg).get('remote_system') is not True


def secrets_plain_on(web_cfg, new_cfg) -> bool:
    """ N201: the save switches gui.secrets_plain on: asked first with the warning """
    return area_of(new_cfg).get('secrets_plain') is True and area_of(web_cfg).get('secrets_plain') is not True


def switch_changes(web_cfg, new_cfg) -> list:
    """ [(switch, 'on'|'off' before, after)] of SWITCHES the save changes (audit gui_switch, SKIZZE §3) """
    old, new = area_of(web_cfg), area_of(new_cfg)
    out = []
    for key in SWITCHES:
        was, now = old.get(key) is True, new.get(key) is True
        if was != now:
            out.append((key, 'on' if was else 'off', 'on' if now else 'off'))
    return out


def address(form_or_area: dict) -> str:
    host = str(form_or_area.get('host', '')).strip() or LOOPBACK_HOST
    port = form_or_area.get('port', '')
    return f'[{host}]:{port}' if ':' in host else f'{host}:{port}'


def start_hint(form: dict):
    """ (tag, string key) of the form as entered, or None when off """
    if not form.get('enabled'):
        return None
    if plain(form):
        return 'alert', 'rgui_hint_plain'       # N199 SOLL A: red, no error (the save is not refused)
    host = str(form.get('host', '')).strip() or LOOPBACK_HOST
    return ('up', 'rgui_hint_local') if is_loopback(host) else ('up', 'rgui_hint_tls')


def run_state(status, enabled: bool):
    """ what the core really does: (tag, string key, argument) or None. status: web.service status() (or None
    without the web service); its 'gui' entry - unknown while the service does not report the area """
    if not isinstance(status, Mapping) or not isinstance(status.get(GUI_AREA), Mapping):
        return ('wait', 'rgui_run_unknown', '') if enabled else None
    entry = status[GUI_AREA]
    if entry.get('running'):
        addr = entry.get('address') or ('', '')
        return 'up', 'rgui_run_on', address({'host': str(addr[0]), 'port': addr[1]})
    problem = entry.get('problem')
    if problem in (None, '', 'off'):
        return None
    return 'down', 'rgui_run_problem', str(problem)

