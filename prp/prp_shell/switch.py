"""
PRIO 104 K1b: the local way to switch the console (spec prp.md D.2): the settings page through the facade
prp/prp_shell/ui_port.py. No command line (user decision N190).

Never from the net: the facade commands are local only and CORE_ONLY in core/ui_port/net_admin.py, PRP SET_CONFIG
refuses the prefix admin_shell, an import never switches it on. Every change writes one audit line 'prp_shell'
(state on/off, the number of calls, root_ok, transcript), never a key. Tk-free.
"""
import copy

from fnc.ax25_fnc import validate_ax25Call
from prp.prp_shell import LIMITS, NO_CALL_WILDCARDS, limits as shell_limits

CALLS_MAX = 32                  # admin calls in the list (a station has a handful of sysops)
CALL_MAX = 9                    # 'MD1ABC-15'

def check_calls(calls) -> list:
    """ the admin calls (with SSID, upper case, each once); ValueError naming what is wrong, never 'everyone' """
    if not isinstance(calls, (list, tuple)):
        raise ValueError('calls must be a list')
    if len(calls) > CALLS_MAX:
        raise ValueError(f'at most {CALLS_MAX} calls')
    out = []
    for call in calls:
        if not isinstance(call, str) or len(call.strip()) > CALL_MAX:
            raise ValueError(f'a call has at most {CALL_MAX} characters')
        call = call.strip().upper()
        if call in NO_CALL_WILDCARDS:
            raise ValueError("'*' and 'all' are no calls: name every admin call")
        if not validate_ax25Call(call):
            raise ValueError(f'{call} is not a valid call')
        if call not in out:
            out.append(call)
    return out


def check_limit(key, value) -> int:
    """ D.2 (KOORDINATION D5, R72): one of the four limits, a whole number inside its range; ValueError naming
    the range otherwise (no clamping here: the operator sees what was refused) """
    _default, low, high = LIMITS[key]
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{key} must be a whole number {low}..{high}')
    return value


def changed(prp_cfg, on=None, calls=None, root_ok=None, transcript=None, limits=None) -> dict:
    """ a copy of prp_cfg with the given settings (None: kept); limits: {LIMITS key: number}, each checked;
    ValueError for a bad value (then nothing is changed) """
    new = copy.deepcopy(prp_cfg) if isinstance(prp_cfg, dict) else {}
    for key, value in (limits or {}).items():
        if key not in LIMITS:
            raise ValueError(f'{key} is no console limit')
        new[key] = check_limit(key, value)
    for key, value in (('admin_shell', on), ('admin_shell_root_ok', root_ok),
                       ('admin_shell_transcript', transcript)):
        if value is None:
            continue
        if not isinstance(value, bool):
            raise ValueError(f'{key} must be true or false')
        new[key] = value
    if calls is not None:
        new['admin_shell_calls'] = check_calls(calls)
    return new


def audit_detail(new: dict) -> dict:
    """ the audit fields of a change: no call list (only its length), never a key """
    return {'state': 'on' if new.get('admin_shell') is True else 'off',
            'calls': len(new.get('admin_shell_calls') or []),
            'root_ok': 1 if new.get('admin_shell_root_ok') is True else 0,
            'transcript': 1 if new.get('admin_shell_transcript') is True else 0,
            **{key[len('admin_shell_'):]: value for key, value in shell_limits(new).items()}}
