"""
Beacons (beacon_tasks) without Tk: list, check, create, change, delete, apply (PRIO 9 E3, DEV-Scheduler).

For CLI BEACON (DEV-CLI, SKIZZE_PRIO9_CLI.md §4) and later the beacon settings. One place for the rules, so the
fixes B1 (no empty digis from blanks in the via field) and B3 (saving never drops a beacon, also not one with
NOCALL) hold for every caller.

    from schedule import beacon_api as ba
    errs = ba.check(beacon, port_ids)                # [] or error codes, see ERRORS
    ok, nr_or_errs = ba.create(port_id=1, repeat_min=30, dest_call='BEACON', via_calls=['MD1DIG'],
                               text='Hallo', own_call='MD1XXX', port_ids=[1])
    ok, errs = ba.update(nr, text='Neu'); ba.set_enabled(nr, False); ba.delete(nr)
    ba.apply(core)                                    # reinit of the beacon tasks + background save

nr is 1-based (position in beacon_tasks, as the settings show the tabs). Every write is read-modify-write of the
whole list under one module lock and goes through POPT_CFG.set_Beacon_tasks, so two CLI sessions do not lose
each other's change. The settings window keeps its own copy while open; its OK writes its view (as today).
Calls in examples are free inventions (MD<n>xxx).
"""
import copy
import threading
from typing import Iterable, List, Optional, Tuple

from cfg.default_config import getNew_BEACON_cfg
from fnc.ax25_fnc import validate_ax25Call
from schedule.popt_sched import getNew_schedule_config

MAX_TEXT_BYTES = 256            # like the settings (byte counter x/256) and BeaconTask (text[:256])
MAX_VIAS = 8                    # AX.25 address field
TYPES = ('Text', 'File', 'MH')
ERRORS = {
    'own_call': 'sender is no valid call (NOCALL is allowed only as a draft, the beacon then does not send)',
    'dest_call': 'destination is no valid call',
    'via': 'a digi is no valid call',
    'via_count': 'more than 8 digis',
    'port': 'unknown port',
    'interval': 'interval must be a number > 0 (minutes)',
    'typ': 'type must be Text, File or MH',
    'text_empty': 'a Text beacon needs a text',
    'text_long': f'text longer than {MAX_TEXT_BYTES} bytes (UTF-8)',
    'file': 'a File beacon needs a file in data/beacon (L6)',
    'nr': 'no beacon with this number',
    'origin_max': 'this caller already has the most beacons allowed on this port',
}
_LOCK = threading.RLock()
LOCK = _LOCK        # public: hold it to read and write in one step (create/update/delete take it again: RLock)


def valid_call(call) -> bool:
    """ validate_ax25Call, but False instead of an exception for 'MD1-1-2' and the like """
    try:
        return bool(validate_ax25Call(str(call or '')))
    except (TypeError, ValueError):
        return False


def _cfg():
    from cfg.popt_config import POPT_CFG        # late: tests and tools without the main config
    return POPT_CFG


# ------------------------------------------------------------------ reading
def list_beacons(cfg=None) -> List[dict]:
    """ copies of all beacons, each with 'nr' (1-based) """
    cfg = cfg or _cfg()
    return [dict(copy.deepcopy(b), nr=i + 1) for i, b in enumerate(cfg.get_Beacon_tasks())]


def get(nr: int, cfg=None) -> Optional[dict]:
    beacons = list_beacons(cfg)
    return beacons[nr - 1] if isinstance(nr, int) and 1 <= nr <= len(beacons) else None


def repeat_min(beacon: dict):
    return (beacon.get('scheduler_cfg') or {}).get('repeat_min', 0)


# ------------------------------------------------------------------ rules
def normalize(beacon: dict) -> dict:
    """ a copy: calls upper case and stripped, via without empty entries (B1), defaults for missing keys """
    from schedule.tasks.BeaconTask import via_list      # late: BeaconTask pulls cli.StringVARS (CLI imports us)
    out = getNew_BEACON_cfg()
    out.update(copy.deepcopy(beacon))
    out.pop('nr', None)
    for key in ('own_call', 'dest_call'):
        out[key] = str(out.get(key) or '').strip().upper()
    out['via_calls'] = [v.upper() for v in via_list(out.get('via_calls'))]
    out['scheduler_cfg'] = dict(getNew_schedule_config(), **(out.get('scheduler_cfg') or {}))
    return out


def check(beacon: dict, port_ids: Optional[Iterable] = None) -> List[str]:
    """ error codes of a (normalized) beacon, [] = fine. port_ids None: the port is not checked """
    b = normalize(beacon)
    errs = []
    if b['own_call'] != 'NOCALL' and not valid_call(b['own_call']):
        errs.append('own_call')
    if not valid_call(b['dest_call']):
        errs.append('dest_call')
    if any(not valid_call(v) for v in b['via_calls']):
        errs.append('via')
    if len(b['via_calls']) > MAX_VIAS:
        errs.append('via_count')
    if port_ids is not None and b.get('port_id') not in {int(p) for p in port_ids}:
        errs.append('port')
    try:
        if float(repeat_min(b)) <= 0:
            errs.append('interval')
    except (TypeError, ValueError):
        errs.append('interval')
    if b.get('typ') not in TYPES:
        errs.append('typ')
    text = str(b.get('text') or '')
    if b.get('typ') == 'Text' and not text.strip():
        errs.append('text_empty')
    if len(text.encode('utf-8')) > MAX_TEXT_BYTES:
        errs.append('text_long')
    if b.get('typ') == 'File':
        from schedule.tasks.BeaconTask import resolve_beacon_file     # late, see normalize
        if resolve_beacon_file(b.get('text_filename', ''))[0] is None:
            errs.append('file')
    return errs


def own_call_of_port(port_cfg: Optional[dict]) -> str:
    """ the first station call of a port config (TNN: a node beacon goes out with the port's call), else NOCALL """
    calls = (port_cfg or {}).get('parm_StationCalls') or []
    return str(calls[0]).upper() if calls else 'NOCALL'


# ------------------------------------------------------------------ writing (read-modify-write under _LOCK)
def _write(fnc, cfg=None):
    cfg = cfg or _cfg()
    with _LOCK:
        beacons = [copy.deepcopy(b) for b in cfg.get_Beacon_tasks()]
        result = fnc(beacons)
        if result[0]:
            cfg.set_Beacon_tasks(beacons)      # B3: every beacon goes back, NOCALL drafts included
        return result


def _origin_match(beacon: dict, origin: Optional[str], prefix: Optional[str]) -> bool:
    got = beacon.get('origin')
    if not isinstance(got, str):
        return False
    return got.startswith(prefix) if prefix is not None else got == origin


def count_origin(origin: Optional[str] = None, port_id=None, cfg=None, prefix: Optional[str] = None) -> int:
    """ beacons created by origin (e.g. 'cli:MD1XXX'), or by every origin starting with prefix ('cli:' = all
    CLI callers), on port_id if given """
    cfg = cfg or _cfg()
    return sum(1 for b in cfg.get_Beacon_tasks()
               if _origin_match(b, origin, prefix) and (port_id is None or b.get('port_id') == port_id))


def create(port_id: int, repeat_min: float, dest_call: str, via_calls=(), text: str = '', own_call: str = 'NOCALL',
           enabled: bool = True, typ: str = 'Text', port_ids: Optional[Iterable] = None, cfg=None,
           origin: Optional[str] = None, origin_max: Optional[int] = None, origin_prefix: Optional[str] = None,
           **extra) -> Tuple[bool, object]:
    """ a new beacon at the end -> (True, nr) or (False, [error codes]). cmd_poll etc. from getNew_BEACON_cfg
    (E1: command with poll bit), extra keys (e.g. move, pid) as given. origin: who created it ('cli:<CALL>'),
    kept in the beacon; update() never changes it. origin_max: refuse with 'origin_max' when origin already has
    that many beacons on port_id - counted and appended in one step under the lock (CLI>SCHEDULER-7).
    origin_prefix: count every origin starting with it instead ('cli:' = all CLI callers together, CLI-8). """
    beacon = getNew_BEACON_cfg()
    beacon.update(extra)
    if origin is not None:
        beacon['origin'] = str(origin)
    beacon.update(port_id=int(port_id), dest_call=dest_call, via_calls=list(via_calls or ()), text=text,
                  own_call=own_call, is_enabled=bool(enabled), typ=typ)
    beacon['scheduler_cfg'] = dict(getNew_schedule_config(), repeat_min=repeat_min)
    beacon = normalize(beacon)
    errs = check(beacon, port_ids)
    if errs:
        return False, errs

    def _do(beacons):
        if origin_max is not None and (origin is not None or origin_prefix is not None) and sum(
                1 for b in beacons if _origin_match(b, origin, origin_prefix)
                and b.get('port_id') == beacon['port_id']) >= int(origin_max):
            return False, ['origin_max']
        beacons.append(beacon)
        return True, len(beacons)
    return _write(_do, cfg)


_FIELDS = ('port_id', 'dest_call', 'via_calls', 'text', 'own_call', 'is_enabled', 'typ', 'text_filename',
           'cmd_poll', 'pid')


def update(nr: int, port_ids: Optional[Iterable] = None, cfg=None, **changes) -> Tuple[bool, List[str]]:
    """ change fields of beacon nr (keys of _FIELDS, plus repeat_min / move for its plan) -> (ok, errors) """
    unknown = set(changes) - set(_FIELDS) - {'repeat_min', 'move'}
    if unknown:
        raise TypeError(f'unknown beacon fields: {sorted(unknown)}')

    def _do(beacons):
        if not isinstance(nr, int) or not 1 <= nr <= len(beacons):
            return False, ['nr']
        b = normalize(beacons[nr - 1])
        for key in _FIELDS:
            if key in changes:
                b[key] = changes[key]
        for key in ('repeat_min', 'move'):
            if key in changes:
                b['scheduler_cfg'][key] = changes[key]
        b = normalize(b)
        errs = check(b, port_ids)
        if errs:
            return False, errs
        beacons[nr - 1] = b
        return True, []
    return _write(_do, cfg)


def set_enabled(nr: int, enabled: bool, cfg=None) -> Tuple[bool, List[str]]:
    """ on/off without checking the rest (an old beacon with a flaw can still be switched off) """
    def _do(beacons):
        if not isinstance(nr, int) or not 1 <= nr <= len(beacons):
            return False, ['nr']
        beacons[nr - 1]['is_enabled'] = bool(enabled)
        return True, []
    return _write(_do, cfg)


def delete(nr: int, cfg=None) -> Tuple[bool, List[str]]:
    def _do(beacons):
        if not isinstance(nr, int) or not 1 <= nr <= len(beacons):
            return False, ['nr']
        del beacons[nr - 1]
        return True, []
    return _write(_do, cfg)


def apply(core=None, cfg=None) -> bool:
    """ after writes: the beacon tasks re-read the list (core.reinit_beacon_task) and the main config is saved in
    the background (POPT_CFG.request_save). core None: only saved (tests, tools). """
    cfg = cfg or _cfg()
    if core is not None and hasattr(core, 'reinit_beacon_task'):
        core.reinit_beacon_task()
    request = getattr(cfg, 'request_save', None)
    return bool(request()) if callable(request) else False
