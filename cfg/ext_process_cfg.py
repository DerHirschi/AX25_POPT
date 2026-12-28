"""
Config of managed external programs (DEV-Direwolf), main config key 'ext_process'.

A list of instance dicts; see core/ext_process/direwolf.py new_instance_cfg().
normalize_ext_process_cfg() only fixes types and drops garbage. The real
checks (paths, programs, conf) happen when the instances are loaded
(core/ext_process/profiles.py), so a broken entry never stops PoPT.

Paths and arguments are local settings only (GUI/config file), never set over
PRP or other remote ways (PLAN_PROTOKOLL §3.5.4).
"""
import copy
import math

# direwolf_conf imports only stdlib and cfg.constant (no cycle); schema of 'gen' lives there (R22b NIT)
from core.ext_process import direwolf_conf as dwc
from core.ext_process.manager import (RESTART_BACKOFF, RESTART_MAX, RESTART_WINDOW, STOP_TIMEOUT,
                                      check_restart_params)

EXT_PROCESS_KEYS = dict(
    name='',
    profile='direwolf',
    exe='',
    conf='',
    extra_args=[],
    kiss_port=0,
    autostart=False,
    restart=True,
    ready_timeout=10.0,
    restart_backoff=list(RESTART_BACKOFF),
    restart_max=RESTART_MAX,
    restart_window=RESTART_WINDOW,
    stop_timeout=STOP_TIMEOUT,
    conf_mode=dwc.CONF_MODE_OWN,
    gen=dwc.new_gen(),
    tx_confirm=False,           # R41: Dire Wolf logs PTT on/off ('-d o'). Stays False for a stored instance
                                # without the key (R42: only NEW instances get it on, direwolf.new_instance_cfg)
)
EXT_PROCESS_MAX = 16


def _norm_one(raw: dict):
    if not isinstance(raw, dict):
        return None
    out = copy.deepcopy(EXT_PROCESS_KEYS)
    for key in ('name', 'profile', 'exe', 'conf'):
        val = raw.get(key, out[key])
        out[key] = val if isinstance(val, str) else out[key]
    args = raw.get('extra_args', [])
    if isinstance(args, (list, tuple)):
        out['extra_args'] = [a for a in args if isinstance(a, str)]
    kp = raw.get('kiss_port', 0)
    out['kiss_port'] = kp if isinstance(kp, int) and not isinstance(kp, bool) and 0 <= kp <= 65535 else 0
    for key in ('autostart', 'restart', 'tx_confirm'):
        val = raw.get(key, out[key])
        out[key] = val if isinstance(val, bool) else out[key]    # only real bools ('False' is no True)
    try:
        rt = float(raw.get('ready_timeout', out['ready_timeout']))
        out['ready_timeout'] = rt if math.isfinite(rt) and 1.0 <= rt <= 120.0 else EXT_PROCESS_KEYS['ready_timeout']
    except (TypeError, ValueError):
        pass
    # restart/stop values one by one: an invalid one falls back to the factory value
    for key, idx in (('restart_backoff', 0), ('restart_max', 1), ('restart_window', 2), ('stop_timeout', 3)):
        args = [RESTART_BACKOFF, RESTART_MAX, RESTART_WINDOW, STOP_TIMEOUT]
        args[idx] = raw.get(key, args[idx])
        try:
            val = check_restart_params(*args, min_wait=1.0)[idx]
            out[key] = list(val) if key == 'restart_backoff' else val
        except ValueError:
            pass
    mode = raw.get('conf_mode', dwc.CONF_MODE_OWN)
    out['conf_mode'] = mode if mode in dwc.CONF_MODES else dwc.CONF_MODE_OWN
    out['gen'] = dwc.normalize_gen(raw.get('gen'))
    if not out['name']:
        return None
    return out


def normalize_ext_process_cfg(raw) -> list:
    """ Normalized copy: list of instance dicts with unique names, max EXT_PROCESS_MAX """
    ret, names = [], set()
    if not isinstance(raw, (list, tuple)):
        return ret
    for item in raw:
        one = _norm_one(item)
        if one is None or one['name'] in names:
            continue
        names.add(one['name'])
        ret.append(one)
        if len(ret) >= EXT_PROCESS_MAX:
            break
    return ret


def keep_checked_adevice(new_list: list, old_list) -> list:
    """ R77 (SECURITY>DIREWOLF-30 SOLL 1): an audio value of the old one-field form that the per-device rule
        refuses (e.g. with '@') stays only when it is the stored value of the same instance, checked here against
        the stored config - never by what a client or form says. Set new (window, cfg.set, import, a new
        instance): the stored value of that instance comes back, without one the factory value. Lists normalized. """
    stored = {i.get('name'): i.get('gen') or {} for i in old_list or [] if isinstance(i, dict)}
    out = []
    for inst in new_list:
        gen = inst.get('gen') or {}
        _rx, _tx, ok = dwc.split_adevice(gen.get('adevice', ''), gen.get('adevice_out', ''))
        was = stored.get(inst.get('name'))
        if not ok and not (was is not None and was.get('adevice') == gen.get('adevice')
                           and not was.get('adevice_out') and not gen.get('adevice_out')):
            inst = copy.deepcopy(inst)
            back = was if was is not None and dwc.split_adevice(was.get('adevice', ''),
                                                                 was.get('adevice_out', ''))[2] else None
            inst['gen']['adevice'] = back['adevice'] if back else dwc.GEN_DEFAULTS['adevice']
            inst['gen']['adevice_out'] = back['adevice_out'] if back else dwc.GEN_DEFAULTS['adevice_out']
        out.append(inst)
    return out
