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
    for key in ('autostart', 'restart'):
        out[key] = bool(raw.get(key, out[key]))
    try:
        rt = float(raw.get('ready_timeout', out['ready_timeout']))
        out['ready_timeout'] = rt if math.isfinite(rt) and 1.0 <= rt <= 120.0 else EXT_PROCESS_KEYS['ready_timeout']
    except (TypeError, ValueError):
        pass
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
