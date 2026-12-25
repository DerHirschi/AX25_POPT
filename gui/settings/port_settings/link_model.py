"""
Port settings, link part of AXIP and AX.25 kernel ports (U4, Lücken-Audit R42, KOORDINATION>AX25-47, DEV-AX25):
* parm_full_duplex (AXIP: send without waiting for reception to end; also announced in XID, ax25Connection),
* parm_axip_watch (AXIP: warn on a closed UDP port, changing source port or firewall, axip_watch.py),
* parm_kernel_outgoing (AX.25 kernel port: what other programs send on the interface, kernel_const.py),
* parm_axip_i_dupe_s (AXIP: window of the I-frame duplicate filter, axip_dupe.py, R43 AX25-52).
Tk-free; the widgets sit in the connection group of tab.py (_build_link). Types from cfg/schema/ax25.py.

A value the user did not change is not written back (like device_model): an unchanged port saves
byte-identical, also with an odd stored type (1 instead of True) or an unknown kernel mode (hand edit).
parm_axip_fail is gone (R43 gap audit): no code read it (only the MH list counts AXIP failures, per station).
"""
from ax25.ax25_ports.axip_dupe_const import AXIP_I_DUPE_DEFAULT_S     # R62: without the filter class
from ax25.ax25_ports.kernel_const import KERNEL_OUTGOING_MODES, KERNEL_OUTGOING_DEFAULT
from ax25.ax25_ports.port_limits import PORT_LIMITS

GROUP_AXIP = 'axip_link'
GROUP_KERNEL = 'kernel_link'
AXIP_TYPES = ('AXIP',)
KERNEL_TYPES = ('AX25KERNEL',)
DEFAULTS = dict(parm_full_duplex=False, parm_axip_watch=True, parm_kernel_outgoing=KERNEL_OUTGOING_DEFAULT,
                parm_axip_i_dupe_s=AXIP_I_DUPE_DEFAULT_S)
BOOL_FIELDS = (('full_duplex', 'parm_full_duplex'), ('axip_watch', 'parm_axip_watch'))
KERNEL_FIELD = ('kernel_outgoing', 'parm_kernel_outgoing')
DUPE_FIELD = ('axip_i_dupe', 'parm_axip_i_dupe_s')
# text keys (cfg/string_tab_tnc2emu.py, _ACKW part of DEV-AX25)
FIELD_LABELS = dict(full_duplex='t2e_full_duplex', axip_watch='t2e_axip_watch', kernel_outgoing='t2e_kernel_out',
                    axip_i_dupe='t2e_axip_i_dupe')
MODE_LABELS = {mode: f't2e_kernel_out_{mode}' for mode in KERNEL_OUTGOING_MODES}


def groups(choice: str) -> set:
    """ link field groups of a type choice (model.groups_of adds them; Multiport slaves have none) """
    if choice in AXIP_TYPES:
        return {GROUP_AXIP}
    if choice in KERNEL_TYPES:
        return {GROUP_KERNEL}
    return set()


def _stored(cfg: dict, key: str):
    return cfg.get(key, DEFAULTS[key])


def form_of(cfg: dict) -> dict:
    form = {field: bool(_stored(cfg, key)) for field, key in BOOL_FIELDS}
    mode = str(_stored(cfg, KERNEL_FIELD[1]))
    form[KERNEL_FIELD[0]] = mode if mode in KERNEL_OUTGOING_MODES else KERNEL_OUTGOING_DEFAULT
    form[DUPE_FIELD[0]] = str(_stored(cfg, DUPE_FIELD[1]))
    return form


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def apply_to_cfg(new: dict, cfg: dict, form: dict, choice: str, errors: list = None) -> bool:
    """ form -> new (port config, a copy of cfg); only the groups the type shows.
        errors: [(field, text key, format args)] like model.collect.
        -> True when the kernel mode changed (the port must be reopened, schema restart=True) """
    shown = groups(choice)
    errors = [] if errors is None else errors
    if GROUP_AXIP in shown:
        for field, key in BOOL_FIELDS:
            value = bool(form.get(field, DEFAULTS[key]))
            if value != bool(_stored(cfg, key)):
                new[key] = value
        field, key = DUPE_FIELD
        text = str(form.get(field, _stored(cfg, key))).strip()
        if text != str(_stored(cfg, key)).strip():          # unchanged: the stored value stays as it is
            value = _int(text)
            low, high = PORT_LIMITS[key]
            if value is None:
                errors.append((field, 'tn_err_number', ()))
            elif not low <= value <= high:
                errors.append((field, 'tn_err_range', (low, high)))
            else:
                new[key] = value
    if GROUP_KERNEL in shown:
        field, key = KERNEL_FIELD
        value = form.get(field)
        if value in KERNEL_OUTGOING_MODES and value != form_of(cfg)[field]:
            new[key] = value
            return True
    return False
