"""
Tk-free model of the settings tab "Digipeater" (K7, gui/settings/guiDigiSettings.py).

digi_cfg = {station call: {...}} (POPT_CFG.get_digi_CFG / set_digi_CFG), read per frame by
ax25Port._rx_managed_digi and ax25Digi.AX25DigiConnection, so a saved change applies at once.

The two flags digi_ssid_port / digi_auto_port are one choice for the TX port; at runtime
digi_ssid_port wins over digi_auto_port (ax25Digi), the form shows that as one value:
    'ssid' (SSID = port number), 'mh' (port from the MH list), 'rx' (the receiving port).

errors: list of (field, string key, format args) like gui/settings/port_settings.
"""
from cfg.default_config import getNew_digi_cfg

TX_PORT_MODES = ('ssid', 'mh', 'rx')
# field: (low, high) – 0 = off for max_buff and max_n2 (ax25Digi._check_buffer_limit_RxConn)
LIMITS = dict(max_buff=(0, 100000), max_n2=(0, 15), last_rx_fail_sec=(10, 3600))
BOOL_KEYS = ('digi_enabled', 'managed_digi', 'short_via_calls', 'UI_short_via')
FIELD_LABELS = dict(max_buff='cfg_digi_max_buff', max_n2='cfg_digi_max_n2', last_rx_fail_sec='cfg_digi_rx_fail')


def tx_port_mode(cfg: dict) -> str:
    if cfg.get('digi_ssid_port', True):
        return 'ssid'
    if cfg.get('digi_auto_port', True):
        return 'mh'
    return 'rx'


def form_from_cfg(cfg: dict) -> dict:
    base = getNew_digi_cfg()
    base.update(cfg or {})
    form = {key: bool(base.get(key)) for key in BOOL_KEYS}
    form['tx_port'] = tx_port_mode(base)
    for key in LIMITS:
        form[key] = str(base.get(key, ''))
    return form


def collect(form: dict, old_cfg: dict = None):
    """ form -> (cfg, errors); keys this tab does not know stay as they are in old_cfg. """
    cfg = getNew_digi_cfg()
    cfg.update(old_cfg or {})
    errors = []
    for key in BOOL_KEYS:
        cfg[key] = bool(form.get(key))
    mode = form.get('tx_port') if form.get('tx_port') in TX_PORT_MODES else 'ssid'
    cfg['digi_ssid_port'] = mode == 'ssid'
    cfg['digi_auto_port'] = mode == 'mh'
    for key, (low, high) in LIMITS.items():
        try:
            value = int(str(form.get(key, '')).strip())
        except ValueError:
            value = None
        if value is None or not low <= value <= high:
            errors.append((key, 'cfg_err_number', (FIELD_LABELS[key], low, high)))
            continue
        cfg[key] = value
    return cfg, errors


def is_changed(new_cfg: dict, old_cfg: dict) -> bool:
    """ Compares what the tab can change (old configs may hold both port flags True). """
    old = getNew_digi_cfg()
    old.update(old_cfg or {})
    if tx_port_mode(old) != tx_port_mode(new_cfg):
        return True
    return any(new_cfg.get(key) != old.get(key) for key in BOOL_KEYS + tuple(LIMITS))
