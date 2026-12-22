"""
Port settings, link part of AXIP and AX.25 kernel ports (U4, Lücken-Audit R42, KOORDINATION>AX25-47, DEV-AX25):
* parm_full_duplex (AXIP: send without waiting for reception to end; also announced in XID, ax25Connection),
* parm_axip_watch (AXIP: warn on a closed UDP port, changing source port or firewall, axip_watch.py),
* parm_kernel_outgoing (AX.25 kernel port: what other programs send on the interface, kernel_const.py).
Tk-free; the widgets sit in the connection group of tab.py (_build_link). Types from cfg/schema/ax25.py.

A value the user did not change is not written back (like device_model): an unchanged port saves
byte-identical, also with an odd stored type (1 instead of True) or an unknown kernel mode (hand edit).
parm_axip_fail has no field: no code reads it (only the MH list counts AXIP failures, per station).
"""
from ax25.ax25_ports.kernel_const import KERNEL_OUTGOING_MODES, KERNEL_OUTGOING_DEFAULT

GROUP_AXIP = 'axip_link'
GROUP_KERNEL = 'kernel_link'
AXIP_TYPES = ('AXIP',)
KERNEL_TYPES = ('AX25KERNEL',)
DEFAULTS = dict(parm_full_duplex=False, parm_axip_watch=True, parm_kernel_outgoing=KERNEL_OUTGOING_DEFAULT)
BOOL_FIELDS = (('full_duplex', 'parm_full_duplex'), ('axip_watch', 'parm_axip_watch'))
KERNEL_FIELD = ('kernel_outgoing', 'parm_kernel_outgoing')
# text keys (cfg/string_tab_tnc2emu.py, _ACKW part of DEV-AX25)
FIELD_LABELS = dict(full_duplex='t2e_full_duplex', axip_watch='t2e_axip_watch', kernel_outgoing='t2e_kernel_out')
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
    return form


def apply_to_cfg(new: dict, cfg: dict, form: dict, choice: str) -> bool:
    """ form -> new (port config, a copy of cfg); only the groups the type shows.
        -> True when the kernel mode changed (the port must be reopened, schema restart=True) """
    shown = groups(choice)
    if GROUP_AXIP in shown:
        for field, key in BOOL_FIELDS:
            value = bool(form.get(field, DEFAULTS[key]))
            if value != bool(_stored(cfg, key)):
                new[key] = value
    if GROUP_KERNEL in shown:
        field, key = KERNEL_FIELD
        value = form.get(field)
        if value in KERNEL_OUTGOING_MODES and value != form_of(cfg)[field]:
            new[key] = value
            return True
    return False
