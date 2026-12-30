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
* B25 (R82, DEV-AX25 AX25>GUI-2-12, B-0587): the serial line format parm_serial_bytesize / parity / stopbits /
  rtscts / write_timeout (KISS serial and 6PACK), the KISS serial waits parm_kiss_banner_wait /
  parm_kiss_close_wait (ms) and parm_tcp_send_timeout (ms, KISS TCP and the Dire Wolf port, not AGWPE). Factory
  values as before (8 N 1, no RTS/CTS, write timeout from the baud rate); every change restarts the port.
parm_kiss_smack stays in the KISS window of the port (gui/settings/guiKISS_Settings.py, PRIO 39 G3).
Tk-free; the widgets are built in tab.py (_build_device). Limits from ax25/ax25_ports/port_limits.PORT_LIMITS.

A value the user did not change is not written back: an unchanged port saves byte-identical, also when the
stored value has another type (1 instead of True) or lies outside the limits of the field (old hand edit).
Multiport slaves get no fields: their master restarts the device (AX25Port._reconnect_enabled).
"""
from ax25.ax25_ports.port_limits import PORT_LIMITS, B25_DEFAULTS_MS
from ax25.ax25_ports.serial_const import SERIAL_BYTESIZES, SERIAL_PARITIES, SERIAL_STOPBITS
from ax25.ax25_ports.serial_opt import SERIAL_DEFAULTS

GROUP_LINES = 'serial_lines'
GROUP_DEVICE = 'device'
GROUP_TNC = 'tnc_probe'
GROUP_TCP = 'tcp_connect'
GROUP_FORMAT = 'serial_format'      # B25
GROUP_KISS_WAIT = 'kiss_wait'       # B25
GROUP_TCP_SEND = 'tcp_send'         # B25
LINES_TYPES = ('KISSSER',)
TNC_TYPES = ('KISSSER',)
RECONNECT_TYPES = ('KISSTCP', 'KISSSER', '6PACK', 'AGWPE-TCP', 'AX25KERNEL', 'DIREWOLF')   # 6PACK: AX25 926683ab6
TCP_TYPES = ('KISSTCP', 'AGWPE-TCP', 'DIREWOLF')      # the drivers that build a TCP link (KissTCP, AGWPE_TCP)
FORMAT_TYPES = ('KISSSER', '6PACK')                   # B25: the serial drivers (KISSSerial, SixPackSerial)
KISS_WAIT_TYPES = ('KISSSER',)
TCP_SEND_TYPES = ('KISSTCP', 'DIREWOLF')              # B25: KissTCP only (the Dire Wolf port is one), not AGWPE
DEFAULTS = dict(parm_serial_apply_lines=False, parm_dev_reconnect=True, parm_dev_backoff_max=30,
                parm_tnc_probe=False, parm_tnc_probe_kiss_exit=False, parm_tnc_auto_kiss=False,
                parm_tnc_store_ok=False, parm_tcp_connect_timeout=3, **SERIAL_DEFAULTS, **B25_DEFAULTS_MS)
FIELD_LABELS = dict(dev_backoff='t2e_dev_backoff', tcp_connect='t2e_tcp_connect',
                    serial_bytesize='pset_serial_bytesize', serial_parity='pset_serial_parity',
                    serial_stopbits='pset_serial_stopbits', serial_write_timeout='pset_serial_write_timeout',
                    kiss_banner_wait='pset_kiss_banner_wait', kiss_close_wait='pset_kiss_close_wait',
                    tcp_send='pset_tcp_send')
_INT_FIELDS = (('dev_backoff', 'parm_dev_backoff_max', GROUP_DEVICE),
               ('tcp_connect', 'parm_tcp_connect_timeout', GROUP_TCP),
               ('serial_write_timeout', 'parm_serial_write_timeout', GROUP_FORMAT),
               ('kiss_banner_wait', 'parm_kiss_banner_wait', GROUP_KISS_WAIT),
               ('kiss_close_wait', 'parm_kiss_close_wait', GROUP_KISS_WAIT),
               ('tcp_send', 'parm_tcp_send_timeout', GROUP_TCP_SEND))
# B25: (field, key, group, choices) - the form holds the text, the config bytesize as int, the others as text
CHOICE_FIELDS = (('serial_bytesize', 'parm_serial_bytesize', GROUP_FORMAT, tuple(str(n) for n in SERIAL_BYTESIZES)),
                 ('serial_parity', 'parm_serial_parity', GROUP_FORMAT, SERIAL_PARITIES),
                 ('serial_stopbits', 'parm_serial_stopbits', GROUP_FORMAT, SERIAL_STOPBITS))
_CHOICE_INT = frozenset(('parm_serial_bytesize',))
ACCESS_KEYS = ('parm_kiss_TXD', 'parm_kiss_Pers', 'parm_kiss_Slot', 'parm_kiss_Tail')   # PORT_TYPE_DEFAULTS (B25)
_BOOL_FIELDS = (('serial_apply_lines', 'parm_serial_apply_lines', GROUP_LINES),
                ('dev_reconnect', 'parm_dev_reconnect', GROUP_DEVICE),
                ('tnc_probe', 'parm_tnc_probe', GROUP_TNC),
                ('tnc_probe_kiss_exit', 'parm_tnc_probe_kiss_exit', GROUP_TNC),
                ('tnc_auto_kiss', 'parm_tnc_auto_kiss', GROUP_TNC),
                ('tnc_store_ok', 'parm_tnc_store_ok', GROUP_TNC),
                ('serial_rtscts', 'parm_serial_rtscts', GROUP_FORMAT))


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
    if choice in FORMAT_TYPES:
        result.add(GROUP_FORMAT)
    if choice in KISS_WAIT_TYPES:
        result.add(GROUP_KISS_WAIT)
    if choice in TCP_SEND_TYPES:
        result.add(GROUP_TCP_SEND)
    return result


def group_keys(groups) -> set:
    """ the config keys the device fields of groups write (model.keys_of_groups) """
    return {key for fields in (_BOOL_FIELDS, _INT_FIELDS, CHOICE_FIELDS) for _f, key, group, *_c in fields
            if group in groups}


def _stored(cfg: dict, key: str):
    return cfg.get(key, DEFAULTS[key])


def form_of(cfg: dict) -> dict:
    return dict(serial_apply_lines=bool(_stored(cfg, 'parm_serial_apply_lines')),
                dev_reconnect=bool(_stored(cfg, 'parm_dev_reconnect')),
                dev_backoff=str(_stored(cfg, 'parm_dev_backoff_max')),
                tcp_connect=str(_stored(cfg, 'parm_tcp_connect_timeout')),
                serial_rtscts=bool(_stored(cfg, 'parm_serial_rtscts')),
                serial_write_timeout=str(_stored(cfg, 'parm_serial_write_timeout')),
                kiss_banner_wait=str(_stored(cfg, 'parm_kiss_banner_wait')),
                kiss_close_wait=str(_stored(cfg, 'parm_kiss_close_wait')),
                tcp_send=str(_stored(cfg, 'parm_tcp_send_timeout')),
                **{field: str(_stored(cfg, key)) for field, key, _group, _choices in CHOICE_FIELDS},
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
    for field, key, group, choices in CHOICE_FIELDS:
        if group not in shown:
            continue
        text = str(form.get(field, '')).strip()
        if text == str(_stored(cfg, key)).strip():
            continue                            # unchanged (also an old hand edit outside the choices)
        if text not in choices:
            errors.append((field, 'pset_err_choice', (', '.join(choices),)))
        else:
            new[key] = int(text) if key in _CHOICE_INT else text


def type_change_hint(old_typ: str, new_typ: str, cfg: dict) -> dict:
    """ B25 (DEV-AX25: suggest, never overwrite): a SAVED port changes its type - {key: factory value of the new
        type} where the port's channel access values (PORT_TYPE_DEFAULTS: TXD, persistence, slot, tail) differ;
        {} when nothing differs or the type has no table. The tab asks the user before it takes them. """
    from cfg.default_config import port_type_defaults
    if str(old_typ or '') == str(new_typ or ''):
        return {}
    wanted = port_type_defaults(new_typ)
    keys = [k for k in ACCESS_KEYS if k in wanted]
    return {k: wanted[k] for k in keys if cfg.get(k) != wanted[k]}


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
