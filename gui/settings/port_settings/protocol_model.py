"""
Port settings, protocol part (R35, DEV-TNC): EAX.25 (parm_eax_*) and DAMA (parm_dama_*) of a radio port;
PRIO 50 (DEV-AX25): T2 learning and answers before the wait after RX (parm_T2_learn, parm_rx_wait_bypass);
PRIO 9 L3 (2) (DEV-AX25): UI gateway ALIAS-n (parm_ui_gateway);
U4 (DEV-AX25): digi wait after RX (parm_digi_TXD_factor); R46 S5: managed digi links at most (parm_digi_max_links).
Tk-free; the widgets are built in tab.py (_build_protocol). Types and limits come from the config schema
(cfg/schema/ax25.py), which reads them from the drivers (eax_config.EAX_LIMITS, dama_slave/dama_master.RANGES):
one source for schema, window and driver.

The main values are always visible (EAX mode, DAMA slave mode, masters, DAMA master); the fine values only
in the expert part (EXPERT). A value the user did not change is not written back: an unchanged port saves
byte-identical, also with old types (EAX mode 1 instead of 'accept') or hand edits outside the limits.
"""
import re

from ax25.ax25_l3.eax_config import EAX_MODES, eax_mode_of
from ax25.ax25_ports.dama_const import DAMA_SLAVE_MODES      # R60: without the DAMA logic
from ax25.ax25_ports.port_limits import RX_WAIT_BYPASS_MODES
from cfg.schema.ax25 import ENTRIES as AX25_ENTRIES       # pure since R60 (test_schema_prefix_pure)
from cfg.schema.lookup import find_in, validate_entry

GROUP = 'protocol'
_PATH = 'port_cfgs.*.'

# (form field, config key); order = order in the window
MAIN = (('eax_mode', 'parm_eax_mode'), ('dama_slave_mode', 'parm_dama_slave_mode'),
        ('dama_masters', 'parm_dama_masters'), ('dama_master', 'parm_dama_master'))
EXPERT_EAX = (('eax_maxframe', 'parm_eax_maxframe'), ('eax_fallback_tries', 'parm_eax_fallback_tries'),
              ('eax_burst_max_s', 'parm_eax_burst_max_s'), ('eax_dm_fallback', 'parm_eax_dm_fallback'),
              ('eax_xid', 'parm_eax_xid'), ('eax_xid_answer_s', 'parm_eax_xid_answer_s'))
EXPERT_SLAVE = (('dama_min_frames', 'parm_dama_min_frames'), ('dama_window_s', 'parm_dama_window_s'),
                ('dama_lost_s', 'parm_dama_lost_s'), ('dama_back_s', 'parm_dama_back_s'))
EXPERT_MASTER = (('dama_tout_s', 'parm_dama_tout_s'), ('dama_max_prio', 'parm_dama_max_prio'),
                 ('dama_idle_after_s', 'parm_dama_idle_after_s'), ('dama_idle_poll_s', 'parm_dama_idle_poll_s'),
                 ('dama_pause_every_s', 'parm_dama_pause_every_s'), ('dama_n2', 'parm_dama_n2'),
                 ('dama_max_poll_violations', 'parm_dama_max_poll_violations'),
                 ('dama_mc_rotation', 'parm_dama_mc_rotation'))
# PRIO 50 (DEV-AX25): T2 learning, answers before the wait after RX (ax25Conn._t2_learn_check, AX25Port._tx_bypass_rx_wait)
EXPERT_ACK = (('t2_learn', 'parm_T2_learn'), ('rx_wait_bypass', 'parm_rx_wait_bypass'),
              ('frmr_resets_max', 'parm_frmr_resets_max'),     # AX-FRMR1: resets after FRMR without progress
              ('t1_hold_total', 'parm_T1_hold_total'))          # R42 TX confirmation: total T1 hold (Cleanup N1)
# PRIO 9 L3 (2) (DEV-AX25): UI gateway ALIAS-n (AX25Port._rx_ui_gateway)
EXPERT_GW = (('ui_gateway', 'parm_ui_gateway'),)
# U4 (Lücken-Audit R42, DEV-AX25): wait of the digipeater after each reception (ax25Port.digi_wait_s)
EXPERT_DIGI = (('digi_txd_factor', 'parm_digi_TXD_factor'),
               ('digi_max_links', 'parm_digi_max_links'))     # R46 S5 (DEV-AX25 140d76ea8), 0 = no limit
# gap audit r53 (KOORDINATION>GUI-2-66 point 4): RNR channel courtesy (ax25/ax25_l3/rnr_courtesy.py, schema group
# ax25.courtesy; port values = defaults of its links)
EXPERT_RNR = (('rnr', 'parm_rnr_courtesy'), ('rnr_hold_s', 'parm_rnr_courtesy_hold_s'),
              ('rnr_max_s', 'parm_rnr_courtesy_max_s'), ('rnr_rr_min_s', 'parm_rnr_courtesy_rr_min_s'),
              ('rnr_active_s', 'parm_rnr_courtesy_active_s'), ('rnr_ui', 'parm_rnr_courtesy_ui'),
              ('rnr_own', 'parm_rnr_courtesy_own'))
EXPERT_AX25 = EXPERT_ACK + EXPERT_GW + EXPERT_DIGI       # DEV-AX25 groups (not EAX/DAMA)
EXPERT = EXPERT_EAX + EXPERT_SLAVE + EXPERT_MASTER + EXPERT_AX25
# gap audit R71 (P99 B rule 7, DEV-AX25): T1 held on a foreign carrier (Dire Wolf DCD); on the AX.25 page beside the
# T1 values (tab.py _build_ax25) - the expert page has no line left at 1280x720 (test_gui_port_expert_fit_themes)
AX25_TIMER = (('t1_hold_dcd', 'parm_T1_hold_dcd'),)
FIELDS = MAIN + EXPERT + EXPERT_RNR + AX25_TIMER    # RNR courtesy: on the main page (tab.py), not in the expert part
KEY_OF = dict(FIELDS)
CHOICES = dict(eax_mode=EAX_MODES, dama_slave_mode=DAMA_SLAVE_MODES, rx_wait_bypass=RX_WAIT_BYPASS_MODES)
FIELD_LABELS = {field: f't2e_{field}' for field, _key in FIELDS}
_SPLIT = re.compile(r'[\s,;]+')


_DEFAULTS = {}


def default(key: str):
    """ factory default (cfg/default_config.getNew_port_cfg), read on first use (no import cycle) """
    if not _DEFAULTS:
        from cfg.default_config import getNew_port_cfg
        cfg = getNew_port_cfg()
        _DEFAULTS.update({k: cfg[k] for _field, k in FIELDS})
    value = _DEFAULTS[key]
    return list(value) if isinstance(value, list) else value


def entry_of(key: str) -> dict:
    return find_in(AX25_ENTRIES, _PATH.replace('*', '0') + key)


def type_of(field: str) -> str:
    return entry_of(KEY_OF[field])['type']


def range_of(field: str):
    return entry_of(KEY_OF[field])['range']


def shows(groups) -> bool:
    """ every port with AX.25 link parameters (not Telnet, TNC2-EMU, Mesh) """
    return 'ax25' in groups


# ------------------------------------------------------------------ values
def _choice_of(field: str, value) -> str:
    if field == 'eax_mode':
        return eax_mode_of(value)
    value = str(value).strip().lower()
    return value if value in CHOICES[field] else 'off'


def _calls_of(value) -> list:
    if isinstance(value, str):
        value = _SPLIT.split(value)
    if not isinstance(value, (list, tuple)):
        return []
    return [str(call).strip().upper() for call in value if str(call).strip()]


def fmt_number(value) -> str:
    """ 60.0 -> '60', 0.5 -> '0.5', 3 -> '3' """
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float):
        return f'{value:g}'
    return str(value)


def form_of(cfg: dict) -> dict:
    form = {}
    for field, key in FIELDS:
        value = cfg.get(key, default(key))
        typ = type_of(field)
        if typ == 'choice':
            form[field] = _choice_of(field, value)
        elif typ == 'bool':
            form[field] = bool(value)
        elif typ == 'list':
            form[field] = ' '.join(_calls_of(value))
        else:
            form[field] = fmt_number(value)
    return form


def _number(text, typ):
    text = str(text).strip().replace(',', '.')
    try:
        return int(text) if typ == 'int' else float(text)
    except ValueError:
        return None


def _same_number(value, stored) -> bool:
    if isinstance(stored, bool) or not isinstance(stored, (int, float)):
        return False
    return value == stored


def apply_to_cfg(new: dict, cfg: dict, form: dict, errors: list):
    """ form -> new (port config, a copy of cfg); errors: [(field, text key, format args)] like model.collect.
        Writes only what differs from the stored value. """
    for field, key in FIELDS:
        stored = cfg.get(key, default(key))
        raw = form.get(field, form_of(cfg)[field])
        typ = type_of(field)
        if typ == 'choice':
            value = _choice_of(field, raw)
            if value != _choice_of(field, stored):
                new[key] = value
        elif typ == 'bool':
            if bool(raw) != bool(stored):
                new[key] = bool(raw)
        elif typ == 'list':
            calls = _calls_of(raw)
            if calls == _calls_of(stored):
                continue
            ok, normalized, _error = validate_entry(entry_of(key), calls)
            if not ok:
                bad = next(call for call in calls if not validate_entry(entry_of(key), [call])[0])
                errors.append((field, 't2e_err_call', (bad,)))
                continue
            unique = []
            for call in normalized:
                if call not in unique:
                    unique.append(call)
            new[key] = unique
        else:
            value = _number(raw, typ)
            low, high = range_of(field)
            if value is None:
                errors.append((field, 'tn_err_number' if typ == 'int' else 't2e_err_float', ()))
            elif _same_number(value, stored):
                continue                        # unchanged: keep the stored value as it is
            elif not low <= value <= high:
                errors.append((field, 'tn_err_range', (fmt_number(low), fmt_number(high))))
            else:
                new[key] = value


def expert_changed(cfg: dict) -> bool:
    """ open the expert part at once when a fine value differs from the default """
    return any(cfg.get(key, default(key)) != default(key) for _field, key in EXPERT)


def dama_master_effective(form: dict) -> bool:
    """ eax_config.dama_master_wanted: the master only runs with the DAMA slave mode off """
    return bool(form.get('dama_master')) and _choice_of('dama_slave_mode', form.get('dama_slave_mode')) == 'off'
