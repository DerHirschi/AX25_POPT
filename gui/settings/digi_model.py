"""
Tk-free model of the settings tab "Digipeater" (K7, gui/settings/guiDigiSettings.py).

digi_cfg = {station call: {...}} (POPT_CFG.get_digi_CFG / set_digi_CFG), read per frame by
ax25Port._rx_managed_digi and ax25Digi.AX25DigiConnection, so a saved change applies at once.

The TX port is one choice. At runtime tx_port_rule wins when set (PRIO 38 D5, CLI/PRP), else digi_ssid_port
wins over digi_auto_port (ax25Digi.tx_port_rule); the form shows that as one value:
    'ssid' (SSID = port number), 'mh' (port from the MH list), 'rx' (the receiving port).
A changed choice (or a set rule) writes tx_port_rule, both flags always (before, the flags only: a set tx_port_rule
kept the old rule and the window choice did nothing).

R43 gap audit (KOORDINATION>AX25-60, DEV-AX25): the D3-D5 keys rnr_frames_factor, digi_dm_on_fail, max_vias,
digi_alias, ui_dupe_sec and ui_mh_rx_port got fields. A value the user did not change is not written back.

R47 (DEV-NetRom, BEFUND_DIGI_L2_R46 6.4): downlink_path (choice), collision_ssid, ssid_port_ui_only, ui_port_ssid,
alias_any_ssid - all as before by default.

R46 S1 (DEV-AX25 fa894f022): digi_ssids, the SSIDs 1-15 the digi also works for when the station call has no SSID
(empty = every SSID with a port of that number); the form shows it as text "1, 7", saved as a sorted list.

errors: list of (field, string key, format args) like gui/settings/port_settings.
"""
from cfg.default_config import getNew_digi_cfg
from cfg.schema.digi import DIGI_MAX_VIAS, RNR_FRAMES_FACTOR_MAX, UI_DUPE_SEC_MAX
from fnc.ax25_fnc import validate_ax25Call

TX_PORT_MODES = ('ssid', 'mh', 'rx')
# field: (low, high) – 0 = off for max_buff and max_n2 (ax25Digi._check_buffer_limit_RxConn);
# rnr_frames_factor 0 = max_buff bytes instead (ax25Digi); max_vias: AX.25 allows 8 (ax25Port.DIGI_MAX_VIAS);
# ui_dupe_sec 0 = off (ax25Port._digi_ui_dupe)
LIMITS = dict(rnr_frames_factor=(0, RNR_FRAMES_FACTOR_MAX), max_buff=(0, 100000), max_n2=(0, 15),
              last_rx_fail_sec=(10, 3600), max_vias=(1, DIGI_MAX_VIAS), ui_dupe_sec=(0, UI_DUPE_SEC_MAX))
# R46 S4 (DEV-AX25): 'short_via_calls' gone, it never had an effect (BEFUND_DIGI_L2_R46 B4)
BOOL_KEYS = ('digi_enabled', 'managed_digi', 'UI_short_via', 'digi_dm_on_fail', 'ui_mh_rx_port',
             'station_ports_only',      # R46 S2
             'collision_ssid', 'ssid_port_ui_only', 'ui_port_ssid', 'alias_any_ssid')     # R47 (DEV-NetRom)
DOWNLINK_PATHS = ('full', 'entry')      # R47 L2, same as ax25Digi.DOWNLINK_PATHS (not imported: the model stays light)
TEXT_KEYS = ('digi_alias',)
LIST_KEYS = ('digi_ssids',)
SSID_RANGE = (1, 15)
FIELD_LABELS = dict(max_buff='cfg_digi_max_buff', max_n2='cfg_digi_max_n2', last_rx_fail_sec='cfg_digi_rx_fail',
                    rnr_frames_factor='cfg_digi_rnr_factor', max_vias='cfg_digi_max_vias',
                    ui_dupe_sec='cfg_digi_ui_dupe', digi_alias='cfg_digi_alias', digi_ssids='cfg_digi_ssids')


def tx_port_mode(cfg: dict) -> str:
    """ same as ax25Digi.tx_port_rule (not imported: the model stays light) """
    rule = str(cfg.get('tx_port_rule', '') or '')
    if rule in TX_PORT_MODES:
        return rule
    if cfg.get('digi_ssid_port', True):
        return 'ssid'
    if cfg.get('digi_auto_port', True):
        return 'mh'
    return 'rx'


def downlink_path(cfg: dict) -> str:
    path = str(cfg.get('downlink_path', 'full') or 'full')
    return path if path in DOWNLINK_PATHS else 'full'


def form_from_cfg(cfg: dict) -> dict:
    base = getNew_digi_cfg()
    base.update(cfg or {})
    form = {key: bool(base.get(key)) for key in BOOL_KEYS}
    form['tx_port'] = tx_port_mode(base)
    form['downlink_path'] = downlink_path(base)
    for key in LIMITS:
        form[key] = str(base.get(key, ''))
    form['digi_alias'] = str(base.get('digi_alias', '') or '')
    form['digi_ssids'] = ssids_text(base.get('digi_ssids'))
    return form


def ssids_text(value) -> str:
    """ stored list -> "1, 7" (an odd stored value shows as it is) """
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item) for item in value)
    return '' if value is None else str(value)


def parse_ssids(text):
    """ "1, 7 15" -> [1, 7, 15] (sorted, no doubles); None when an item is no number in SSID_RANGE """
    out = set()
    for item in str(text or '').replace(',', ' ').replace(';', ' ').split():
        try:
            value = int(item)
        except ValueError:
            return None
        if not SSID_RANGE[0] <= value <= SSID_RANGE[1]:
            return None
        out.add(value)
    return sorted(out)


def _alias_of(text) -> str:
    return str(text or '').strip().upper()


def collect(form: dict, old_cfg: dict = None):
    """ form -> (cfg, errors); keys this tab does not know stay as they are in old_cfg. """
    cfg = getNew_digi_cfg()
    cfg.update(old_cfg or {})
    errors = []
    for key in BOOL_KEYS:
        if key in form:
            cfg[key] = bool(form.get(key))
    mode = form.get('tx_port') if form.get('tx_port') in TX_PORT_MODES else 'ssid'
    if mode != tx_port_mode(cfg) or cfg.get('tx_port_rule'):
        cfg['tx_port_rule'] = mode              # the rule wins at runtime: keep it in step with the choice
    cfg['digi_ssid_port'] = mode == 'ssid'
    cfg['digi_auto_port'] = mode == 'mh'
    if form.get('downlink_path') in DOWNLINK_PATHS and form['downlink_path'] != downlink_path(cfg):
        cfg['downlink_path'] = form['downlink_path']
    for key, (low, high) in LIMITS.items():
        if key not in form:
            continue
        try:
            value = int(str(form.get(key, '')).strip())
        except ValueError:
            value = None
        if value is None or not low <= value <= high:
            errors.append((key, 'cfg_err_number', (FIELD_LABELS[key], low, high)))
            continue
        if value != cfg.get(key):
            cfg[key] = value
    if 'digi_alias' in form:
        alias = _alias_of(form.get('digi_alias'))
        if alias != _alias_of(cfg.get('digi_alias', '')):
            if alias and not validate_ax25Call(alias):
                errors.append(('digi_alias', 'cfg_err_digi_alias', (alias,)))
            else:
                cfg['digi_alias'] = alias
    if 'digi_ssids' in form:
        text = str(form.get('digi_ssids', '')).strip()
        if text != ssids_text(cfg.get('digi_ssids')).strip():      # unchanged text: the stored value stays
            ssids = parse_ssids(text)
            if ssids is None:
                errors.append(('digi_ssids', 'cfg_err_digi_ssids', SSID_RANGE))
            elif ssids != list(cfg.get('digi_ssids') or []):
                cfg['digi_ssids'] = ssids
    return cfg, errors


def is_changed(new_cfg: dict, old_cfg: dict) -> bool:
    """ Compares what the tab can change (old configs may hold both port flags True). """
    old = getNew_digi_cfg()
    old.update(old_cfg or {})
    if tx_port_mode(old) != tx_port_mode(new_cfg) or downlink_path(old) != downlink_path(new_cfg):
        return True
    return any(new_cfg.get(key) != old.get(key) for key in BOOL_KEYS + tuple(LIMITS) + TEXT_KEYS + LIST_KEYS)
