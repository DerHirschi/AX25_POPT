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

from core.ext_process import direwolf as dw
from core.ext_process import direwolf_conf as dwc
from core.ext_process.direwolf_setup import default_name, port_mycall, port_tcp  # noqa: F401 (also used by the views)
from core.ext_process import manager as em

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
)
# stage 2: form fields of the generated conf (form key g_<key>)
GEN_INT_FIELDS  = ('arate', 'modem', 'ptt_gpio', 'dcd_gpio', 'txdelay', 'txtail', 'slottime', 'persist', 'dwait',
                   'fx25tx', 'il2ptx')
GEN_STR_FIELDS  = ('adevice', 'ptt_type', 'ptt_device', 'ptt_line')
GEN_BOOL_FIELDS = ('ptt_invert', 'fulldup')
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
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_ext_process_cfg()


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
    cfg = dw.new_instance_cfg(**(inst_cfg or {}))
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
        tx_confirm=cfg.get('tx_confirm') is True,    # no widget (yet): carried through, so a save keeps it
        **gen_form(cfg),
    )


def gen_form(cfg: dict) -> dict:
    """ conf_mode + g_<key> strings/bools of an instance config """
    mode = cfg.get('conf_mode', dwc.CONF_MODE_OWN)
    gen = dwc.normalize_gen(cfg.get('gen'))
    out = dict(conf_mode=mode if mode in dwc.CONF_MODES else dwc.CONF_MODE_OWN)
    for key in GEN_INT_FIELDS:
        out[f'g_{key}'] = str(gen[key])
    for key in GEN_STR_FIELDS:
        out[f'g_{key}'] = gen[key]
    for key in GEN_BOOL_FIELDS:
        out[f'g_{key}'] = bool(gen[key])
    return out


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


def connection_values(cfg: dict, form: dict = None):
    """ (host, port) shown when DIREWOLF is chosen: 127.0.0.1 and the KISSPORT of the conf (8001).
        A host that is not this computer (port was KISSTCP to another one) becomes 127.0.0.1 """
    parm = tuple((cfg or {}).get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
    host, port = parm[0], parm[1]
    if not port and form and form.get('conf'):
        info, _err = dw.read_conf(form['conf'])
        port = info.kiss_port if info is not None and info.kiss_port else 0
    return (host if is_local_host(host) else DEFAULT_HOST), str(port or dw.DW_DEFAULT_KISSPORT)


# ------------------------------------------------------------------ collect
def _float(text):
    try:
        return float(str(text).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None


# PRIO 39 D1: taken from the KISS parameters of the port, not from the form (one source)
FROM_PORT_KISS = tuple(key for key, _parm in dwc.PORT_KISS_KEYS) + ('fulldup',)


def port_kiss_summary(port_cfg) -> tuple:
    """ (TXDELAY, PERSIST, SLOTTIME, TXTAIL, full duplex) the generated conf takes from the port """
    gen = dwc.with_port_kiss(dwc.new_gen(), port_cfg)
    return gen['txdelay'], gen['persist'], gen['slottime'], gen['txtail'], gen['fulldup']


def gen_from_form(form: dict, port_cfg=None, from_port_kiss: bool = True):
    """ -> (gen dict, errors) from the g_<key> fields; MYCALL from the port.
        from_port_kiss (generated mode): the KISS timing from the port, not from the form.
        Off ('own' mode): the stored g_ values are kept as they are (no change, no reinit). """
    errors = []
    gen = dwc.new_gen(mycall=port_mycall(port_cfg))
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
    for key in GEN_BOOL_FIELDS:
        if not (from_port_kiss and key in FROM_PORT_KISS):
            gen[key] = bool(form.get(f'g_{key}', gen[key]))
    if from_port_kiss:
        gen.update(dwc.port_kiss_values(port_cfg))
    return gen, errors


def instance_from_form(form: dict, port_cfg=None):
    """ -> (instance cfg dict, errors). Paths stay as typed (strip only).
        port_cfg: the port being saved (stage 2: MYCALL and KISSPORT of the generated conf). """
    errors = []
    inst = dw.new_instance_cfg(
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
    mode = form.get('conf_mode', dwc.CONF_MODE_OWN)
    inst['conf_mode'] = mode if mode in dwc.CONF_MODES else dwc.CONF_MODE_OWN
    inst['gen'], gen_errors = gen_from_form(form, port_cfg, inst['conf_mode'] == dwc.CONF_MODE_POPT)
    if inst['conf_mode'] == dwc.CONF_MODE_POPT:
        errors += gen_errors
        inst['kiss_port'] = port_tcp(port_cfg)
    else:
        if gen_errors:                          # not used: keep the stored values valid
            inst['gen'] = dwc.new_gen(mycall=port_mycall(port_cfg))
    return inst, errors


def check_instance(inst: dict, check_files: bool = True):
    """ -> (errors [(field, key, args)], warnings [str]) via the Dire Wolf profile check """
    errs, warnings, _info = dw.check_instance_cfg(inst, check_files=check_files)
    errors = []
    for text in errs:
        field = text.split(':', 1)[0].strip().replace('gen.', 'g_')
        errors.append((f'dw_{field}' if f'dw_{field}' in FIELD_LABELS else 'dw_name', 'dw_err_text', (text,)))
    return errors, warnings


def apply_to_cfg(new: dict, form: dict, errors: list, check_files: bool = True):
    """ model.collect() hook for kind 'direwolf': port saved as KISSTCP + instance reference """
    dwf = form.get('direwolf') or {}
    inst, errs = instance_from_form(dwf, new)
    errors += errs
    if not errs:
        more, _warn = check_instance(inst, check_files=check_files)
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
        the saved port). True if the instance config changed (port reinit restarts the program). """
    if cfg is None:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG
    inst, errors = instance_from_form(form.get('direwolf') or {}, port_cfg)
    if errors:
        return False
    old_list = cfg.get_ext_process_cfg()
    old = find_instance(inst['name'], old_list)
    if old is not None and not isinstance((form.get('direwolf') or {}).get('tx_confirm'), bool):
        inst['tx_confirm'] = old.get('tx_confirm') is True     # R42: a stored instance keeps its switch
    new_list = merge_instance(old_list, inst)
    cfg.set_ext_process_cfg(new_list)
    stored = find_instance(inst['name'], cfg.get_ext_process_cfg())
    return stored != find_instance(inst['name'], old_list)


def gen_preview(form: dict, port_cfg=None):
    """ (text of the generated conf, errors [str]) for the preview """
    gen, errs = gen_from_form(form or {}, port_cfg)
    if errs:
        return '', ['{}: number'.format(field[5:]) for field, _k, _a in errs]
    kiss = port_tcp(port_cfg)
    errors = dwc.check_gen(gen, kiss)
    if errors:
        return '', errors
    return dwc.build_conf(gen, kiss), []


def audio_choices(devices) -> list:
    """ Combobox values 'plughw:1,0' from list_audio_devices() and a label per value """
    return [dev for dev, _label in devices or []]


def conf_hints(form: dict, port_cfg=None):
    """ [(state tag, text)] about the conf for the view: warnings of the check, KISS port """
    dwf = form or {}
    if dwf.get('conf_mode') == dwc.CONF_MODE_POPT:
        hints = [('up', 'dw_hint_gen', ())]
        if not port_mycall(port_cfg):
            hints.append(('down', 'dw_hint_gen_nocall', ()))
        if dwf.get('g_ptt_type', 'none') == 'none':
            hints.append(('wait', 'dw_hint_ptt_vox', ()))
        elif dwf.get('g_ptt_type') == 'gpio':
            hints.append(('wait', 'dw_hint_gpio', (dwf.get('g_ptt_gpio', ''),)))
        return hints
    conf = str(dwf.get('conf', '') or '').strip()
    if not conf:
        return [('off', 'dw_hint_no_conf', ())]
    info, err = dw.read_conf(conf)
    if info is None:
        return [('down', 'dw_err_text', (err,))]
    hints = [('wait', 'dw_err_text', (w,)) for w in info.warnings()]
    if info.kiss_port:
        hints.append(('up', 'dw_hint_kissport', (info.kiss_port,)))
    channels = conf_file_channels(conf)
    if len(channels) > 1:       # Lückenprüfung L1: two channels only with an own conf; one PoPT port per channel
        hints.append(('wait', 'dw_hint_channels', (', '.join(str(c) for c in channels),)))
    if info.gpio_pins:
        pins = ', '.join(str(p) for _c, p, _l in info.gpio_pins)
        hints.append(('wait', 'dw_hint_gpio', (pins,)))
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
    if not has_tx_lines(dw.build_argv(inst)):
        hints.append(('wait', 'dw_txc_hint_nolines', ()))
    if (port_cfg or {}).get('parm_kiss_F_Duplex', 0):
        hints.append(('wait', 'dw_txc_hint_duplex', ()))
    return hints


# ------------------------------------------------------------------ status
def status_of(snapshot):
    """ (state tag, text key, args) for the header line of the view """
    if not snapshot:
        return 'off', 'dw_st_not_loaded', ()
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


def timing_rows(rows, form: dict) -> list:
    """ Rows of the timing block: DCD GPIO only where GPIO exists (Linux, Lückenprüfung L2) - or when a value is
        stored, so the check can report it and the user can clear it """
    stored = str(form.get('g_dcd_gpio', -1)).strip() not in ('', '-1')
    return [k for k in rows if k != 'dcd_gpio' or 'gpio' in dwc.ptt_types() or stored]


def conf_file_channels(path: str) -> list:
    """ radio channels of an own direwolf.conf (direwolf_conf.conf_channels), [] if it cannot be read """
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read(256 * 1024)
    except OSError:
        return []
    return sorted(dwc.conf_channels(text))
