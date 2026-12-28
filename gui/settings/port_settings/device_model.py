"""
Port settings, device part (R34, DEV-TNC): form values and checks for
* parm_serial_apply_lines (KISS serial: set DTR/RTS/XON-XOFF also on Linux/Windows, PRIO 39 G2/F3),
* parm_dev_reconnect / parm_dev_backoff_max (device restart after a loss, X3b; drivers KISS TCP/serial,
  AGWPE TCP, AX.25 kernel and the Dire Wolf port, which is KISS TCP).
* parm_tcp_connect_timeout (TNC S2, R78: how long the TCP connect to a KISS TCP / AGWPE / Dire Wolf server waits,
  default 3 s; before fixed 0.2 s),
* parm_tnc_auto_kiss / parm_tnc_store_ok (PRIO 45b: switch the TNC to KISS; consent for stored commands, kept
  per port and taken back by switching it off; the window asks before it is switched on),
* parm_tnc_probe / parm_tnc_probe_kiss_exit (PRIO 45a, KISS serial: probe the TNC when the port opens,
  ax25/ax25_ports/tnc_probe.py; off by default).
parm_kiss_smack stays in the KISS window of the port (gui/settings/guiKISS_Settings.py, PRIO 39 G3).
Tk-free; the widgets are built in tab.py (_build_device). Limits from ax25/ax25_ports/port_limits.PORT_LIMITS.

A value the user did not change is not written back: an unchanged port saves byte-identical, also when the
stored value has another type (1 instead of True) or lies outside the limits of the field (old hand edit).
Multiport slaves get no fields: their master restarts the device (AX25Port._reconnect_enabled).
"""
from ax25.ax25_ports.port_limits import PORT_LIMITS

GROUP_LINES = 'serial_lines'
GROUP_DEVICE = 'device'
GROUP_TNC = 'tnc_probe'
GROUP_TCP = 'tcp_connect'
LINES_TYPES = ('KISSSER',)
TNC_TYPES = ('KISSSER',)
RECONNECT_TYPES = ('KISSTCP', 'KISSSER', '6PACK', 'AGWPE-TCP', 'AX25KERNEL', 'DIREWOLF')   # 6PACK: AX25 926683ab6
TCP_TYPES = ('KISSTCP', 'AGWPE-TCP', 'DIREWOLF')      # the drivers that build a TCP link (KissTCP, AGWPE_TCP)
DEFAULTS = dict(parm_serial_apply_lines=False, parm_dev_reconnect=True, parm_dev_backoff_max=30,
                parm_tnc_probe=False, parm_tnc_probe_kiss_exit=False, parm_tnc_auto_kiss=False,
                parm_tnc_store_ok=False, parm_tcp_connect_timeout=3)
FIELD_LABELS = dict(dev_backoff='t2e_dev_backoff', tcp_connect='t2e_tcp_connect')
_INT_FIELDS = (('dev_backoff', 'parm_dev_backoff_max', GROUP_DEVICE),
               ('tcp_connect', 'parm_tcp_connect_timeout', GROUP_TCP))
_BOOL_FIELDS = (('serial_apply_lines', 'parm_serial_apply_lines', GROUP_LINES),
                ('dev_reconnect', 'parm_dev_reconnect', GROUP_DEVICE),
                ('tnc_probe', 'parm_tnc_probe', GROUP_TNC),
                ('tnc_probe_kiss_exit', 'parm_tnc_probe_kiss_exit', GROUP_TNC),
                ('tnc_auto_kiss', 'parm_tnc_auto_kiss', GROUP_TNC),
                ('tnc_store_ok', 'parm_tnc_store_ok', GROUP_TNC))


def groups(choice: str) -> set:
    """ device field groups of a type choice (model.groups_of adds them) """
    result = set()
    if choice in LINES_TYPES:
        result.add(GROUP_LINES)
    if choice in RECONNECT_TYPES:
        result.add(GROUP_DEVICE)
    if choice in TNC_TYPES:
        result.add(GROUP_TNC)
    if choice in TCP_TYPES:
        result.add(GROUP_TCP)
    return result


def _stored(cfg: dict, key: str):
    return cfg.get(key, DEFAULTS[key])


def form_of(cfg: dict) -> dict:
    return dict(serial_apply_lines=bool(_stored(cfg, 'parm_serial_apply_lines')),
                dev_reconnect=bool(_stored(cfg, 'parm_dev_reconnect')),
                dev_backoff=str(_stored(cfg, 'parm_dev_backoff_max')),
                tcp_connect=str(_stored(cfg, 'parm_tcp_connect_timeout')),
                tnc_probe=bool(_stored(cfg, 'parm_tnc_probe')),
                tnc_probe_kiss_exit=bool(_stored(cfg, 'parm_tnc_probe_kiss_exit')),
                tnc_auto_kiss=bool(_stored(cfg, 'parm_tnc_auto_kiss')),
                tnc_store_ok=bool(_stored(cfg, 'parm_tnc_store_ok')))


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def apply_to_cfg(new: dict, cfg: dict, form: dict, errors: list, choice: str):
    """ form -> new (port config, a copy of cfg); only the groups the type shows.
        errors: [(field, text key, format args)] like model.collect """
    shown = groups(choice)
    for field, key, group in _BOOL_FIELDS:
        if group in shown:
            value = bool(form.get(field, DEFAULTS[key]))
            if value != bool(_stored(cfg, key)):
                new[key] = value
    for field, key, group in _INT_FIELDS:
        if group not in shown:
            continue
        text = str(form.get(field, '')).strip()
        if text == str(_stored(cfg, key)).strip():
            continue                            # unchanged: keep the stored value as it is
        value = _int(text)
        low, high = PORT_LIMITS[key]
        if value is None:
            errors.append((field, 'tn_err_number', ()))
        elif not low <= value <= high:
            errors.append((field, 'tn_err_range', (low, high)))
        else:
            new[key] = value


def kiss_exit_enabled(form: dict) -> bool:
    """ the version read out of KISS and the auto KISS (45b) are parts of the probe """
    return bool(form.get('tnc_probe'))


def probe_text(port) -> str:
    """ last probe result of a running port ('' none: off, not run, other port type) """
    info = getattr(port, 'tnc_info', None)
    return info.text() if info is not None else ''


def backoff_enabled(form: dict) -> bool:
    """ the longest pause only matters with the device restart on """
    return bool(form.get('dev_reconnect'))
