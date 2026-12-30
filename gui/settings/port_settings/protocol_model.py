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
from collections.abc import Mapping

from ax25.ax25_l3.eax_config import EAX_MODES, eax_mode_of
from ax25.ax25_ports.dama_const import DAMA_SLAVE_MODES      # R60: without the DAMA logic
from ax25.ax25_ports.port_limits import CARRIER_MIN_S, RX_WAIT_BYPASS_MODES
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
                ('dama_lost_s', 'parm_dama_lost_s'), ('dama_back_s', 'parm_dama_back_s'),
                # P181 / PRIO 46 criterion 3 (DEV-PRP dama_slave): a master at most this far away, one without locator
                ('dama_max_km', 'parm_dama_max_km'), ('dama_unknown_ok', 'parm_dama_unknown_ok'))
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
# P99 B (KOORDINATION, DEV-AX25 9fcf3e082 schema, DEV-Direwolf 158a92a6e check): the source of "channel busy" of a
# KISS port - Dire Wolf's DCD lines, a GPIO input (the radio's DCD / squelch line) or off; the GPIO values only with
# 'gpio'. Not the field dcd_gpio of direwolf_model (Dire Wolf's own DCD output). On the AX.25 page under the T1 hold.
AX25_DCD = (('dcd_source', 'parm_dcd_source'), ('dcd_pin', 'parm_dcd_gpio_pin'),
            ('dcd_active_low', 'parm_dcd_gpio_active_low'), ('dcd_debounce', 'parm_dcd_gpio_debounce_ms'),
            ('dcd_hold', 'parm_dcd_gpio_hold_ms'))
DCD_GPIO_FIELDS = tuple(field for field, _key in AX25_DCD[1:])
DCD_SOURCES = ('dw_lines', 'gpio', 'off')
# R79 S2 (KOORDINATION>DIREWOLF-34): the radio's PTT line on a GPIO input as the source of the TX confirmation.
# A pin >= 0 sets parm_tx_confirm 'gpio', -1 takes 'gpio' back to 'off' (apply_ptt); in the DCD block, one line
AX25_PTT = (('ptt_pin', 'parm_ptt_gpio_pin'), ('ptt_active_low', 'parm_ptt_gpio_active_low'),
            ('ptt_debounce', 'parm_ptt_gpio_debounce_ms'))
PTT_GPIO_FIELDS = tuple(field for field, _key in AX25_PTT[1:])
# R83 N3 (KOORDINATION): carrier protection, seconds of PTT in one go (0 = off, 5..600; 1..4 refused here, the port
# counts them as 5); on the AX.25 page in row 2 beside T1 max, its state dialog behind the button there
AX25_CARRIER = (('carrier_max', 'parm_carrier_max_s'),)
FIELDS = (MAIN + EXPERT + EXPERT_RNR + AX25_TIMER + AX25_DCD + AX25_PTT     # RNR courtesy: main page (tab.py)
          + AX25_CARRIER)
KEY_OF = dict(FIELDS)
CHOICES = dict(eax_mode=EAX_MODES, dama_slave_mode=DAMA_SLAVE_MODES, rx_wait_bypass=RX_WAIT_BYPASS_MODES,
               dcd_source=DCD_SOURCES)
CHOICE_UNKNOWN = dict(dcd_source='dw_lines')      # an unknown stored value reads as (default: 'off')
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
    return value if value in CHOICES[field] else CHOICE_UNKNOWN.get(field, 'off')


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


def redacted(raw, stored) -> bool:
    """ KOORDINATION F1 (R82): the field still shows the mark of a value the core masked for a network client
        (leaks.REDACTED, e.g. the GPIO pins - key '..._pin'): unchanged, never an error, never written back (cfg.set
        from the net keeps the core's value for a mark, cfg_port._keep_redacted) """
    from core.ui_port.leaks import REDACTED
    return str(stored).strip() == REDACTED and str(raw).strip() == REDACTED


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
            if redacted(raw, stored):
                continue                        # F1: masked by the core, the user did not touch it
            value = _number(raw, typ)
            low, high = range_of(field)
            if value is None:
                errors.append((field, 'tn_err_number' if typ == 'int' else 't2e_err_float', ()))
            elif _same_number(value, stored):
                continue                        # unchanged: keep the stored value as it is
            elif not low <= value <= high:
                errors.append((field, 'tn_err_range', (fmt_number(low), fmt_number(high))))
            elif field == 'carrier_max' and 0 < value < CARRIER_MIN_S:
                errors.append((field, 't2e_err_carrier', (CARRIER_MIN_S, fmt_number(high))))
            else:
                new[key] = value


def expert_changed(cfg: dict) -> bool:
    """ open the expert part at once when a fine value differs from the default """
    return any(cfg.get(key, default(key)) != default(key) for _field, key in EXPERT)


def dcd_shows(groups) -> bool:
    """ P99 B: the source "channel busy" is a setting of KISS ports (schema: 'KISS port only') """
    return 'kiss' in groups


def dcd_gpio_on(form: dict) -> bool:
    return _choice_of('dcd_source', form.get('dcd_source')) == 'gpio'


def dw_pins_of(ext_cfgs) -> set:
    """ the GPIO pins the managed Dire Wolf instances drive as PoPT writes their conf (gen: PTT GPIO, DCD GPIO).
        A conf of the user's own: the core's slow query ext.dw_gpio_pins (the tab asks it, dcd_pin_errors dw_report) """
    pins = set()
    for cfg in list(ext_cfgs or ()):
        if not isinstance(cfg, Mapping) or cfg.get('profile', 'direwolf') != 'direwolf':
            continue
        gen = cfg.get('gen') if isinstance(cfg.get('gen'), Mapping) else {}
        if gen.get('ptt_type') == 'gpio' and isinstance(gen.get('ptt_gpio'), int):
            pins.add(gen['ptt_gpio'])
        if isinstance(gen.get('dcd_gpio'), int) and gen['dcd_gpio'] >= 0:
            pins.add(gen['dcd_gpio'])
    return pins


DCD_WHY = {'bus': 't2e_dcd_why_bus', 'dire_wolf': 't2e_dcd_why_dw', 'popt_gpio': 't2e_dcd_why_gpio',
           'chip': 't2e_dcd_why_chip'}


def _dcd_why(why: str, get) -> str:
    """ one reason of dcd_pin_problems as text: 'port <n>', 'popt_gpio: <its functions>' (0e30d1dfb), a known word,
        else as it comes """
    if why.startswith('port '):
        rest = why.split(' ', 1)[1]
        if rest.endswith(' PTT'):                                       # R79 S2: 'port 3 PTT'
            return get('t2e_ptt_why_port').format(rest[:-4])
        return get('t2e_dcd_why_port').format(rest)
    word, _sep, owners = why.partition(': ')
    text = get(DCD_WHY[word]) if word in DCD_WHY else why
    return f'{text} ({owners})' if owners and word in DCD_WHY else text


def dw_report_hint(report) -> tuple:
    """ (state, text key, args) of the line under the GPIO values: are Dire Wolf's pins known? report: None while
        ext.dw_gpio_pins is asked, a text (why it failed: not reachable, remote - local_only, refused), or its answer.
        Never 'free' when unknown (KOORDINATION): a hint, saving is not blocked (the core checks again at its start
        and falls back to Dire Wolf's lines) """
    if report is None:
        return 'wait', 't2e_dcd_dw_wait', ()
    if not isinstance(report, Mapping):
        return 'down', 't2e_dcd_dw_unchecked', (str(report or '-'),)
    unread = [str(n) for n in (report.get('unread') or ()) if str(n)]
    if unread:
        return 'wait', 't2e_dcd_dw_unread', (', '.join(unread),)
    return 'off', '', ()


def _dw_names(report, pin) -> str:
    by = report.get('by') if isinstance(report, Mapping) else None
    names = by.get(str(pin)) if isinstance(by, Mapping) else None
    return ', '.join(str(n) for n in names or ())


def dcd_pin_errors(port_id, form: dict, cfg: dict, port_cfgs=None, gpio_cfg=None, rules_cfg=None, ext_cfgs=(),
                   get=str, dw_report=None) -> list:
    """ P99 B: [(field, text key, args)] when the GPIO DCD input must not take its pin (DEV-Direwolf
        edge_service.dcd_pin_problems: a bus pin, a pin of the automation GPIO, a PTT/DCD pin of Dire Wolf - also
        from an own direwolf.conf when dw_report (ext.dw_gpio_pins) is there -, the pin of another port). Only when
        source or pin changed - a stored conflict never blocks saving other values (the core falls back to Dire
        Wolf's lines and says so). Frozen answers of the real client go in as they are (edge_service, ef18a11bb).
        get: translated text of a key (the reasons) """
    if not dcd_gpio_on(form):
        return []
    stored_on = _choice_of('dcd_source', cfg.get('parm_dcd_source', default('parm_dcd_source'))) == 'gpio'
    pin_text = str(form.get('dcd_pin', '')).strip()
    if redacted(pin_text, cfg.get('parm_dcd_gpio_pin', default('parm_dcd_gpio_pin'))):
        return []                               # F1: the stored pin, masked for the remote GUI - the core checks it
    if stored_on and pin_text == fmt_number(cfg.get('parm_dcd_gpio_pin', default('parm_dcd_gpio_pin'))):
        return []
    from poptGPIO.edge_service import dcd_pin_problems
    pin = _number(pin_text, 'int')
    dw_pins = sorted(dw_pins_of(ext_cfgs))
    if isinstance(dw_report, Mapping):
        dw_pins += [p for p in (dw_report.get('pins') or ()) if p not in dw_pins]
    why = dcd_pin_problems(port_id, pin if pin is not None else -1, port_cfgs or {}, gpio_cfg or {},
                           rules_cfg or {}, dw_pins)
    if not why:
        return []
    if 'pin' in why:
        return [('dcd_pin', 't2e_err_dcd_pin_none', ())]
    names = _dw_names(dw_report, pin)
    texts = [f'{_dcd_why(w, get)} ({names})' if w == 'dire_wolf' and names else _dcd_why(w, get) for w in why]
    return [('dcd_pin', 't2e_err_dcd_pin', (fmt_number(pin), ', '.join(texts)))]


def ptt_gpio_on(form: dict, cfg: dict = None) -> bool:
    """ R79 S2: a PTT pin is set (>= 0): the TX confirmation comes from the PTT input. F1 (R82): a pin masked for
        the remote GUI ('***', cfg given) is on when the stored TX confirmation is 'gpio' (apply_ptt sets it) """
    if cfg is not None and redacted(form.get('ptt_pin', ''), cfg.get('parm_ptt_gpio_pin', '')):
        return str(cfg.get('parm_tx_confirm', '') or '').strip().lower() == 'gpio'
    pin = _number(form.get('ptt_pin', ''), 'int')
    return pin is not None and pin >= 0


def ptt_dw_keys_gpio(cfg: dict, ext_cfgs=()) -> bool:
    """ R79 S2: the port's managed Dire Wolf keys the PTT through GPIO itself - the PTT input is greyed """
    from poptGPIO.edge_service import dw_keys_ptt_gpio
    return dw_keys_ptt_gpio(str((cfg or {}).get('parm_ext_instance', '') or ''), ext_cfgs)


def apply_ptt(new: dict, cfg: dict, form: dict):
    """ R79 S2: a changed PTT pin switches parm_tx_confirm: >= 0 'gpio', -1 'off' when it was 'gpio'. An unchanged
        pin leaves parm_tx_confirm to the Dire Wolf tab (model._collect_tx_confirm) """
    stored = cfg.get('parm_ptt_gpio_pin', default('parm_ptt_gpio_pin'))
    pin = _number(form.get('ptt_pin', fmt_number(stored)), 'int')
    if pin is None or _same_number(pin, stored):
        return
    stored_mode = str(cfg.get('parm_tx_confirm', 'off') or 'off').strip().lower()
    if pin >= 0:
        new['parm_tx_confirm'] = 'gpio'
    elif stored_mode == 'gpio':
        new['parm_tx_confirm'] = 'off'


def ptt_pin_errors(port_id, form: dict, cfg: dict, port_cfgs=None, gpio_cfg=None, rules_cfg=None, ext_cfgs=(),
                   get=str, dw_report=None) -> list:
    """ R79 S2: [(field, text key, args)] when the GPIO PTT input must not take its pin (edge_service.
        ptt_pin_problems, as dcd_pin_errors) or the port's managed Dire Wolf keys the PTT through GPIO. Only when
        the pin changed """
    if not ptt_gpio_on(form):
        return []
    stored = cfg.get('parm_ptt_gpio_pin', default('parm_ptt_gpio_pin'))
    pin = _number(form.get('ptt_pin', ''), 'int')
    if _same_number(pin, stored) and str(cfg.get('parm_tx_confirm', '')).strip().lower() == 'gpio':
        return []
    if ptt_dw_keys_gpio(cfg, ext_cfgs):
        return [('ptt_pin', 't2e_err_ptt_dw', ())]
    from poptGPIO.edge_service import ptt_pin_problems
    dw_pins = sorted(dw_pins_of(ext_cfgs))
    if isinstance(dw_report, Mapping):
        dw_pins += [p for p in (dw_report.get('pins') or ()) if p not in dw_pins]
    why = ptt_pin_problems(port_id, pin, port_cfgs or {}, gpio_cfg or {}, rules_cfg or {}, dw_pins)
    if not why:
        return []
    if 'pin' in why:
        return [('ptt_pin', 't2e_err_dcd_pin_none', ())]
    names = _dw_names(dw_report, pin)
    texts = [f'{_dcd_why(w, get)} ({names})' if w == 'dire_wolf' and names else _dcd_why(w, get) for w in why]
    return [('ptt_pin', 't2e_err_dcd_pin', (fmt_number(pin), ', '.join(texts)))]


def dama_master_effective(form: dict) -> bool:
    """ eax_config.dama_master_wanted: the master only runs with the DAMA slave mode off """
    return bool(form.get('dama_master')) and _choice_of('dama_slave_mode', form.get('dama_slave_mode')) == 'off'
