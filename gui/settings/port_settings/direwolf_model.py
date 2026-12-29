"""
Port settings, "Direwolf-Port" - Tk-free model (DEV-Direwolf S4, draft for DEV-GUI).

A Direwolf-Port is a KISSTCP port plus a managed program (PLAN_PROTOKOLL §3.5, variant C).
In the type list it appears as the pseudo type DIREWOLF; it is saved as
    parm_PortTyp = 'KISSTCP', parm_ext_instance = <instance name>
and the program settings go into the main config key 'ext_process' (cfg/ext_process_cfg.py).

The form (form['direwolf']) holds strings and bools:
    name, exe, conf, extra_args (one string, split like a command line - never run by a shell),
    autostart, restart, ready_timeout, restart_backoff ("5, 10, 30, 60"), restart_max,
    restart_window, stop_timeout,
    conf_mode ('own' | 'popt', stage 2), g_<key> for every value of the generated conf
    (direwolf_conf.GEN_DEFAULTS without mycall: MYCALL and KISSPORT come from the port itself)
Errors use the format of model.collect(): [(field, text key, format args)].

Status helpers turn ExtProcessManager.snapshot() into (state tag, text key, args) for the view.
No Tk here; tests run without a display.
"""
import shlex

import core.ext_process.direwolf_gen as dwg
import core.ext_process.ext_const as em
from core.ext_process.direwolf_setup import default_name, port_mycall, port_tcp  # noqa: F401 (also used by the views)
from core.ext_process.direwolf_setup import InstanceRefused  # noqa: F401 (the port tab catches it)
from gui.settings.port_settings import direwolf_msgs as dmsg

TYPE_CHOICE = 'DIREWOLF'            # pseudo type in the type list
BASE_TYPE = 'KISSTCP'               # what is saved as parm_PortTyp
KIND = 'direwolf'
GROUPS = {'conn', 'param2', 'kiss', 'ax25', 'stations', 'colors', 'direwolf'}
PARAM_LABELS = ('address', 'pset_tcp_port')
DEFAULT_HOST = '127.0.0.1'

FIELD_LABELS = dict(
    dw_name='dw_name', dw_exe='dw_exe', dw_conf='dw_conf', dw_extra_args='dw_extra_args',
    dw_ready_timeout='dw_ready_timeout', dw_restart_backoff='dw_restart_backoff',
    dw_restart_max='dw_restart_max', dw_restart_window='dw_restart_window', dw_stop_timeout='dw_stop_timeout',
    dw_conf_mode='dw_conf_mode', dw_kiss_port='dw_kiss_port', dw_g_mycall='dw_g_mycall',
    dw_grp_gen='dw_grp_gen', dw_grp_prog='dw_grp_prog',
)
# stage 2: form fields of the generated conf (form key g_<key>)
GEN_INT_FIELDS  = ('arate', 'modem', 'ptt_gpio', 'dcd_gpio', 'txdelay', 'txtail', 'slottime', 'persist', 'dwait',
                   'fx25tx', 'il2ptx')
GEN_STR_FIELDS  = ('adevice', 'adevice_out', 'ptt_type', 'ptt_device', 'ptt_line')
GEN_BOOL_FIELDS = ('ptt_invert', 'dcd_invert', 'fulldup')
# R77: the stored audio value as it was read (form key, never stored): unchanged it may keep the old rule
ADEVICE_OLD_KEY = 'g_adevice_old'
FIELD_LABELS.update({f'dw_g_{key}': f'dw_g_{key}' for key in GEN_INT_FIELDS + GEN_STR_FIELDS + GEN_BOOL_FIELDS})
NUMBER_FIELDS = ('ready_timeout', 'restart_max', 'restart_window', 'stop_timeout')

# manager state -> (state tag for show_state, text key)
STATE_TEXT = {
    em.STATE_STOPPED:  ('off', 'dw_st_stopped'),
    em.STATE_STARTING: ('wait', 'dw_st_starting'),
    em.STATE_RUNNING:  ('up', 'dw_st_running'),
    em.STATE_STOPPING: ('wait', 'dw_st_stopping'),
    em.STATE_EXITED:   ('off', 'dw_st_exited'),
    em.STATE_CRASHED:  ('down', 'dw_st_crashed'),
    em.STATE_GIVEN_UP: ('down', 'dw_st_given_up'),
    em.STATE_FOREIGN:  ('wait', 'dw_st_foreign'),
    em.STATE_FAILED:   ('down', 'dw_st_failed'),
}


# ------------------------------------------------------------------ type
def is_direwolf_cfg(cfg: dict) -> bool:
    return (cfg or {}).get('parm_PortTyp', '') == BASE_TYPE and bool((cfg or {}).get('parm_ext_instance', ''))


def _ext_cfgs():
    """ no list given (a caller without the tab's config source, cfg_source.ext_cfgs): no stored instance """
    return []


def find_instance(name: str, ext_cfgs=None):
    for inst in (_ext_cfgs() if ext_cfgs is None else ext_cfgs):
        if inst.get('name') == name:
            return dict(inst)
    return None


# ------------------------------------------------------------------ form
def _fmt_num(value) -> str:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(val)) if val == int(val) else str(val)


def dw_form(inst_cfg: dict) -> dict:
    cfg = dwg.new_instance_cfg(**(inst_cfg or {}))
    return dict(
        name=str(cfg['name']),
        exe=str(cfg['exe']),
        conf=str(cfg['conf']),
        extra_args=' '.join(shlex.quote(a) for a in cfg.get('extra_args', [])),
        autostart=bool(cfg['autostart']),
        restart=bool(cfg['restart']),
        ready_timeout=_fmt_num(cfg['ready_timeout']),
        restart_backoff=', '.join(_fmt_num(w) for w in cfg['restart_backoff']),
        restart_max=_fmt_num(cfg['restart_max']),
        restart_window=_fmt_num(cfg['restart_window']),
        stop_timeout=_fmt_num(cfg['stop_timeout']),
        tx_confirm=cfg.get('tx_confirm') is True,    # widget: direwolf_views (TX confirmation row)
        **gen_form(cfg),
    )


def gen_form(cfg: dict) -> dict:
    """ conf_mode + g_<key> strings/bools of an instance config """
    mode = cfg.get('conf_mode', dwg.CONF_MODE_OWN)
    gen = dwg.normalize_gen(cfg.get('gen'))
    out = dict(conf_mode=mode if mode in dwg.CONF_MODES else dwg.CONF_MODE_OWN)
    for key in GEN_INT_FIELDS:
        out[f'g_{key}'] = str(gen[key])
    for key in GEN_STR_FIELDS:
        out[f'g_{key}'] = gen[key]
    for key in GEN_BOOL_FIELDS:
        out[f'g_{key}'] = bool(gen[key])
    # R77: an old 'A B' in adevice shows as RX A and TX B; a value the new check refuses stays as it is
    out['g_adevice'], out['g_adevice_out'], _ok = dwg.split_adevice(gen['adevice'], gen['adevice_out'])
    out[ADEVICE_OLD_KEY] = '' if _ok else gen['adevice']
    return out


def adevice_kept(form: dict) -> bool:
    """ the RX field still holds the stored value the R77 check refuses, and TX is empty: it is kept """
    old = str(form.get(ADEVICE_OLD_KEY, '') or '')
    return bool(old) and str(form.get('g_adevice', '') or '').strip() == old and \
        not str(form.get('g_adevice_out', '') or '').strip()


def dw_form_of(port_cfg: dict, ext_cfgs=None) -> dict:
    """ form['direwolf'] for a port config (a new instance name if the port has none) """
    name = (port_cfg or {}).get('parm_ext_instance', '') or default_name((port_cfg or {}).get('parm_PortNr', -1))
    inst = find_instance(name, ext_cfgs) or dict(name=name)
    inst['name'] = name
    return dw_form(inst)


def is_local_host(host) -> bool:
    """ this computer: PoPT starts the managed Dire Wolf here, so only such a host reaches it """
    h = str(host or '').strip().lower()
    return h in ('localhost', '::1', '[::1]') or h.startswith('127.')


def connection_values(cfg: dict, conf=None):
    """ (host, port) shown when DIREWOLF is chosen: 127.0.0.1 and the KISSPORT of the conf (8001).
        A host that is not this computer (port was KISSTCP to another one) becomes 127.0.0.1.
        conf: the answer of ext.dw_conf for the chosen direwolf.conf, if there is one """
    parm = tuple((cfg or {}).get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
    host, port = parm[0], parm[1]
    if not port and isinstance(conf, dict) and conf.get('ok'):
        port = conf.get('kiss_port') or 0
    return (host if is_local_host(host) else DEFAULT_HOST), str(port or dwg.DW_DEFAULT_KISSPORT)


# ------------------------------------------------------------------ collect
def _float(text):
    try:
        return float(str(text).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None


# PRIO 39 D1: taken from the KISS parameters of the port, not from the form (one source)
FROM_PORT_KISS = tuple(key for key, _parm in dwg.PORT_KISS_KEYS) + ('fulldup',)


def port_kiss_summary(port_cfg) -> tuple:
    """ (TXDELAY, PERSIST, SLOTTIME, TXTAIL, full duplex) the generated conf takes from the port """
    gen = dwg.with_port_kiss(dwg.new_gen(), port_cfg)
    return gen['txdelay'], gen['persist'], gen['slottime'], gen['txtail'], gen['fulldup']


def gen_from_form(form: dict, port_cfg=None, from_port_kiss: bool = True):
    """ -> (gen dict, errors) from the g_<key> fields; MYCALL from the port.
        from_port_kiss (generated mode): the KISS timing from the port, not from the form.
        Off ('own' mode): the stored g_ values are kept as they are (no change, no reinit). """
    errors = []
    gen = dwg.new_gen(mycall=port_mycall(port_cfg))
    for key in GEN_INT_FIELDS:
        if from_port_kiss and key in FROM_PORT_KISS:
            continue
        val = _float(form.get(f'g_{key}', gen[key]))
        if val is None or val != int(val):
            errors.append((f'dw_g_{key}', 'tn_err_number', ()))
        else:
            gen[key] = int(val)
    for key in GEN_STR_FIELDS:
        gen[key] = str(form.get(f'g_{key}', gen[key]) or '').strip()
    if not adevice_kept(form):          # R77: a new or changed device only by the per-device rule
        if not dwg.DEVICE_RE.fullmatch(gen['adevice']):
            errors.append(('dw_g_adevice', 'dw_why_adevice', ()))
        if gen['adevice_out'] and not dwg.DEVICE_RE.fullmatch(gen['adevice_out']):
            errors.append(('dw_g_adevice_out', 'dw_why_adevice_out', ()))
    for key in GEN_BOOL_FIELDS:
        if not (from_port_kiss and key in FROM_PORT_KISS):
            gen[key] = bool(form.get(f'g_{key}', gen[key]))
    if from_port_kiss:
        gen.update(dwg.port_kiss_values(port_cfg))
    return gen, errors


def instance_from_form(form: dict, port_cfg=None):
    """ -> (instance cfg dict, errors). Paths stay as typed (strip only).
        port_cfg: the port being saved (stage 2: MYCALL and KISSPORT of the generated conf). """
    errors = []
    inst = dwg.new_instance_cfg(
        name=str(form.get('name', '') or '').strip(),
        exe=str(form.get('exe', '') or '').strip(),
        conf=str(form.get('conf', '') or '').strip(),
        autostart=bool(form.get('autostart')),
        restart=bool(form.get('restart', True)),
    )
    try:
        inst['extra_args'] = shlex.split(str(form.get('extra_args', '') or ''))
    except ValueError:
        errors.append(('dw_extra_args', 'dw_err_args', ()))
    for key in NUMBER_FIELDS:
        val = _float(form.get(key))
        if val is None:
            errors.append((f'dw_{key}', 'tn_err_number', ()))
        else:
            inst[key] = int(val) if key == 'restart_max' and val == int(val) else val
    waits = []
    for part in str(form.get('restart_backoff', '') or '').replace(';', ',').split(','):
        if part.strip():
            val = _float(part)
            if val is None:
                errors.append(('dw_restart_backoff', 'tn_err_number', ()))
                break
            waits.append(val)
    inst['restart_backoff'] = waits
    if isinstance(form.get('tx_confirm'), bool):
        inst['tx_confirm'] = form['tx_confirm']
    mode = form.get('conf_mode', dwg.CONF_MODE_OWN)
    inst['conf_mode'] = mode if mode in dwg.CONF_MODES else dwg.CONF_MODE_OWN
    inst['gen'], gen_errors = gen_from_form(form, port_cfg, inst['conf_mode'] == dwg.CONF_MODE_POPT)
    if inst['conf_mode'] == dwg.CONF_MODE_POPT:
        errors += gen_errors
        inst['kiss_port'] = port_tcp(port_cfg)
    else:
        if gen_errors:                          # not used: keep the stored values valid
            inst['gen'] = dwg.new_gen(mycall=port_mycall(port_cfg))
    return inst, errors


def file_check_key(inst: dict) -> tuple:
    """ what the file check of ext.dw_check depends on: a result for another key is not used """
    inst = inst or {}
    return (str(inst.get('exe', '')), str(inst.get('conf', '')), str(inst.get('conf_mode', '')))


def check_instance(inst: dict, file_check=None):
    """ -> (errors [(field, key, args)], warnings [str]): the values (direwolf_gen, no file is looked at) and, when
        file_check is the core's ext.dw_check answer for these paths ({'key', 'errors', 'warnings'}), its results """
    # 'linux': GPIO is allowed here, the core's ext.dw_check knows the computer Dire Wolf runs on
    errs, warnings, _info = dwg.check_instance_cfg(inst, platform='linux')
    if isinstance(file_check, dict) and tuple(file_check.get('key') or ()) == file_check_key(inst):
        errs = errs + [t for t in file_check.get('errors') or [] if t not in errs]
        warnings = warnings + list(file_check.get('warnings') or [])
    errors = []
    for text in errs:       # KOORDINATION>DIREWOLF-65: in the language of the GUI, without the internal field name
        label, key, args = dmsg.check_msg(text)
        errors.append((label if label in FIELD_LABELS else 'dw_grp_prog', key, args))
    return errors, warnings


def apply_to_cfg(new: dict, form: dict, errors: list):
    """ model.collect() hook for kind 'direwolf': port saved as KISSTCP + instance reference. The file checks are
        the page's last ext.dw_check answer (form['direwolf'][FILE_CHECK_KEY]) when it belongs to these paths """
    dwf = form.get('direwolf') or {}
    inst, errs = instance_from_form(dwf, new)
    errors += errs
    if not errs:
        more, _warn = check_instance(inst, dwf.get(FILE_CHECK_KEY))
        errors += more
    new['parm_PortTyp'] = BASE_TYPE
    new['parm_ext_instance'] = inst['name']
    new['parm_kiss_is_on'] = True
    host, port = (tuple(new.get('parm_PortParm', ('', 0))) + ('', 0))[:2]
    if not is_local_host(host):                 # empty or another computer: PoPT starts Dire Wolf here
        new['parm_PortParm'] = (DEFAULT_HOST, port)


def leave(new: dict):
    """ model.collect() hook for every other kind: no managed instance any more """
    new['parm_ext_instance'] = ''


def merge_instance(ext_cfgs: list, inst: dict) -> list:
    """ Replace the instance with the same name, else append """
    result = [dict(i) for i in ext_cfgs or [] if i.get('name') != inst.get('name')]
    result.append(dict(inst))
    return result


def save_instance(form: dict, cfg=None, port_cfg=None) -> bool:
    """ Store form['direwolf'] in 'ext_process' (call after a successful collect, port_cfg =
        the saved port). True if the instance config changed (port reinit restarts the program). Raises
        InstanceRefused when the config refuses the instance list (nothing stored). """
    if cfg is None:
        return False                    # S2: always the settings window's transaction (cfg_tx)
    inst, errors = instance_from_form(form.get('direwolf') or {}, port_cfg)
    if errors:
        return False
    old_list = cfg.get_ext_process_cfg()
    old = find_instance(inst['name'], old_list)
    if old is not None and not isinstance((form.get('direwolf') or {}).get('tx_confirm'), bool):
        inst['tx_confirm'] = old.get('tx_confirm') is True     # R42: a stored instance keeps its switch
    new_list = merge_instance(old_list, inst)
    if cfg.set_ext_process_cfg(new_list) is False:
        # R77: the config refused it (audio check, logged there) - the window says so, the save stops
        raise InstanceRefused(InstanceRefused.TEXT)
    stored = find_instance(inst['name'], cfg.get_ext_process_cfg())
    return stored != find_instance(inst['name'], old_list)


def gen_preview(form: dict, port_cfg=None):
    """ (text of the generated conf, errors [str]) for the preview """
    gen, errs = gen_from_form(form or {}, port_cfg)
    if errs:
        return '', [f'gen.{field[5:]}: number required' for field, _key, _args in errs]
    kiss = port_tcp(port_cfg)
    errors = dwg.check_gen(gen, kiss)
    if errors:
        return '', errors
    return dwg.build_conf(gen, kiss), []


def audio_choices(devices) -> list:
    """ Combobox values 'plughw:1,0' from list_audio_devices() and a label per value """
    return [dev for dev, _label in devices or []]


FILE_CHECK_KEY = '_file_check'     # in form['direwolf']: the page's last ext.dw_check answer, never stored
CONF_WAIT = 'wait'                  # conf_hints(conf=...): the core's answer is still coming
CONF_NO_CORE = 'no_core'            # ... no connection to the core: nothing could be read


def conf_info(answer):
    """ a DirewolfConfInfo from the answer of ext.dw_conf (None without a readable conf) """
    if not isinstance(answer, dict) or not answer.get('ok'):
        return None
    info = dwg.DirewolfConfInfo()
    info.kiss_ports = [(int(p), c) for p, c in answer.get('kiss_ports') or []]
    info.kiss_disabled = bool(answer.get('kiss_disabled'))
    info.agw_port = answer.get('agw_port', info.agw_port)
    info.channels = list(answer.get('channels') or [])
    info.gpio_pins = [tuple(g) for g in answer.get('gpio_pins') or []]
    info.tx_keywords = [tuple(k) for k in answer.get('tx_keywords') or [] if k and k[0] in dwg.DW_TX_KEYWORDS]
    return info


def file_hints(file_check, inst=None) -> list:
    """ [(state tag, text key, args)] of the file check: its errors and warnings. Nothing while it is coming or
        without a core (the state line says that: status_of(..., files_unchecked=True)), so the group keeps its
        height (window fit, no scroll bars) """
    if not isinstance(file_check, dict) or (inst is not None and
                                            tuple(file_check.get('key') or ()) != file_check_key(inst)):
        return []
    return ([('down', 'dw_err_text', (t,)) for t in file_check.get('errors') or []] +
            [('wait', 'dw_err_text', (t,)) for t in file_check.get('warnings') or []])


def conf_hints(form: dict, port_cfg=None, conf=None):
    """ [(state tag, text)] about the conf for the view: warnings of the check, KISS port. conf: the core's
        ext.dw_conf answer for form['conf'], CONF_WAIT while it is coming, CONF_NO_CORE without a core """
    dwf = form or {}
    answer = conf if isinstance(conf, dict) else None
    if dwf.get('conf_mode') == dwg.CONF_MODE_POPT:
        hints = [('up', 'dw_hint_gen', ())]
        if adevice_kept(dwf):
            hints.append(('wait', 'dw_hint_adevice_old', (dwf.get(ADEVICE_OLD_KEY, ''),)))
        if not port_mycall(port_cfg):
            hints.append(('down', 'dw_hint_gen_nocall', ()))
        if dwf.get('g_ptt_type', 'none') == 'none':
            hints.append(('wait', 'dw_hint_ptt_vox', ()))
        elif dwf.get('g_ptt_type') == 'gpio':
            hints.append(('wait', 'dw_hint_gpio', (dwf.get('g_ptt_gpio', ''),)))
        return hints
    if not str(dwf.get('conf', '') or '').strip():
        return [('off', 'dw_hint_no_conf', ())]
    if answer is None:
        return [('wait', 'dw_hint_conf_unchecked' if conf == CONF_NO_CORE else 'dw_hint_conf_wait', ())]
    info = conf_info(answer)
    if info is None:
        return [('down', 'dw_err_text', (str(answer.get('error') or ''),))]
    hints = [('wait', 'dw_err_text', (w,)) for w in info.warnings()]
    if info.kiss_port:
        hints.append(('up', 'dw_hint_kissport', (info.kiss_port,)))
    channels = sorted(int(c) for c in answer.get('conf_channels') or [])
    if len(channels) > 1:       # Lückenprüfung L1: two channels only with an own conf; one PoPT port per channel
        hints.append(('wait', 'dw_hint_channels', (', '.join(str(c) for c in channels),)))
    if info.gpio_pins:
        pins = ', '.join(str(p) for _c, p, _l in info.gpio_pins)
        hints.append(('wait', 'dw_hint_gpio', (pins,)))
    return hints


def _gen_pins(gen) -> list:
    """ pins a generated conf drives: PTT GPIO, DCD GPIO """
    g = dwg.normalize_gen(gen)
    pins = [g['ptt_gpio']] if g['ptt_type'] == 'gpio' else []
    return pins + ([g['dcd_gpio']] if g['dcd_gpio'] >= 0 else [])


def gpio_clash_hints(form: dict, ext_cfgs=None) -> list:
    """ R77 (SECURITY>DIREWOLF-30 SOLL 2): [(tag, key, (pin, instance))] for a PTT or DCD pin of this generated
        conf that another managed instance's generated conf drives too. Own confs of other instances are read only
        by the core (ext.dw_gpio_pins, the port's DCD check), never here. """
    dwf = form or {}
    if dwf.get('conf_mode') != dwg.CONF_MODE_POPT:
        return []
    gen, errors = gen_from_form(dwf)
    if errors:
        return []
    mine = set(_gen_pins(gen))
    name = str(dwf.get('name', '') or '').strip()
    hints = []
    for inst in ext_cfgs or []:
        if not isinstance(inst, dict) or inst.get('name') == name or inst.get('conf_mode') != dwg.CONF_MODE_POPT:
            continue
        for pin in _gen_pins(inst.get('gen')):
            if pin in mine:
                hints.append(('down', 'dw_hint_gpio_clash', (pin, str(inst.get('name', '')))))
    return hints


def txc_hints(form: dict, port_cfg=None):
    """ R42 B-0141 (DEV-GUI-2): [(state tag, text key, args)] why the port's TX confirmation 'ptt'
    (form['port_tx_confirm']) cannot work as set: Dire Wolf writes no PTT lines (switch off and no '-d o' in the
    extra arguments; the argv as the instance would start), or the port runs KISS full duplex (spec §3.4, §6) """
    dwf = form or {}
    if str(dwf.get('port_tx_confirm', '') or '').strip().lower() != 'ptt':
        return []
    from core.ext_process.tx_confirm import has_tx_lines
    hints = []
    inst, _errors = instance_from_form(dwf, port_cfg)
    if not has_tx_lines(dwg.build_argv(inst)):
        hints.append(('wait', 'dw_txc_hint_nolines', ()))
    if (port_cfg or {}).get('parm_kiss_F_Duplex', 0):
        hints.append(('wait', 'dw_txc_hint_duplex', ()))
    return hints


# KOORDINATION>DIREWOLF-65 (user 29.12.): a new port has nearly every check red; the list must not grow out of
# the page (no scroll bar). At most HINT_ROWS lines, one line each (cut with …, the whole text as tooltip); with more,
# HINT_ROWS - 1 hints and a line with the count and a button for all of them.
HINT_ROWS = 3        # classic +10 % at 1280x720: room for three lines of text
_SEVERITY = {'down': 0, 'wait': 1, 'up': 2, 'off': 3}


def _hint_cause(hint) -> tuple:
    tag, key, args = hint
    if key == dmsg.RAW_KEY and args:
        label, why, why_args = dmsg.check_msg(args[0])
        return why if why == 'dw_why_mycall' else (label, why, tuple(why_args))
    return key, tuple(args)


def sorted_hints(hints) -> list:
    """ errors first, then warnings, then the rest (else in their order); one hint per cause: the same text once,
        the core's 'callsign of the port missing' not next to the page's own hint about it """
    keys = {key for _tag, key, _args in hints}
    seen = {'dw_why_mycall'} if 'dw_hint_gen_nocall' in keys else set()
    out = []
    for hint in hints:
        cause = _hint_cause(hint)
        if cause in seen:
            continue
        seen.add(cause)
        out.append(tuple(hint))
    return sorted(out, key=lambda h: _SEVERITY.get(h[0], len(_SEVERITY)))


def fold_hints(hints, rows: int = HINT_ROWS):
    """ (shown, rest) of sorted_hints(hints): all when they fit in rows lines, else rows - 1 and the rest behind the
        line of more_text() """
    hints = sorted_hints(hints)
    if len(hints) <= rows:
        return hints, []
    return hints[:rows - 1], hints[rows - 1:]


def more_text(rest) -> tuple:
    """ (text key, args) of the line for the hints that are not shown """
    errors = sum(1 for tag, _key, _args in rest if tag == 'down')
    return ('dw_chk_more_err', (len(rest), errors)) if errors else ('dw_chk_more', (len(rest),))


# ------------------------------------------------------------------ status
def status_of(snapshot, files_unchecked: bool = False):
    """ (state tag, text key, args) for the header line of the view; files_unchecked: no core to check the
        program and files (CONFIG-97: the window says so) """
    if not snapshot:
        return ('wait', 'dw_hint_files_unchecked', ()) if files_unchecked else ('off', 'dw_st_not_loaded', ())
    tag, key = STATE_TEXT.get(snapshot.get('state'), ('off', 'dw_st_stopped'))
    if snapshot.get('state') == em.STATE_CRASHED and snapshot.get('next_restart_in') is not None:
        return tag, 'dw_st_crashed_wait', (int(round(snapshot['next_restart_in'])),)
    return tag, key, ()


def detail_rows(snapshot) -> list:
    """ [(text key, value)] below the status """
    if not snapshot:
        return []
    rows = [('dw_pid', str(snapshot.get('pid') or '-')),
            ('dw_uptime', fmt_duration(snapshot.get('uptime', 0)) if snapshot.get('pid') else '-'),
            ('dw_restarts', f"{snapshot.get('restarts', 0)} ({snapshot.get('restarts_window', 0)}"
                            f"/{snapshot.get('restart_max', em.RESTART_MAX)})"),
            ('dw_last_rc', '-' if snapshot.get('last_rc') is None else str(snapshot.get('last_rc')))]
    if snapshot.get('last_error'):
        rows.append(('dw_last_error', str(snapshot['last_error'])))
    if snapshot.get('note'):
        rows.append(('dw_note', str(snapshot['note'])))
    return rows


def fmt_duration(seconds) -> str:
    try:
        seconds = max(0, int(seconds))
    except (TypeError, ValueError):
        return '?'
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f'{hours}:{minutes:02d}:{secs:02d}'


def leftover_pid(snapshot):
    """ PID of a Dire Wolf left over from an earlier PoPT run (button 'End old instance'), else None """
    if not snapshot or snapshot.get('state') != em.STATE_FOREIGN:
        return None
    pid = snapshot.get('leftover_pid')
    return pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 else None


def buttons_enabled(snapshot) -> dict:
    """ Which of start / stop / restart make sense now """
    state = (snapshot or {}).get('state')
    if not snapshot:
        return dict(start=False, stop=False, restart=False)
    running = state in (em.STATE_STARTING, em.STATE_RUNNING)
    return dict(start=state not in (em.STATE_STARTING, em.STATE_RUNNING, em.STATE_STOPPING),
                stop=running or state in (em.STATE_CRASHED, em.STATE_FOREIGN),
                restart=running or state in (em.STATE_CRASHED, em.STATE_GIVEN_UP, em.STATE_EXITED))


def timing_rows(rows, form: dict, ptt_types=dwg.PTT_TYPES) -> list:
    """ Rows of the timing block: DCD GPIO only where GPIO exists (Linux, Lückenprüfung L2) - or when a value is
        stored, so the check can report it and the user can clear it """
    stored = str(form.get('g_dcd_gpio', -1)).strip() not in ('', '-1')
    return [k for k in rows if k != 'dcd_gpio' or 'gpio' in ptt_types or stored]
