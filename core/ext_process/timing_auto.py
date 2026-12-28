"""
P99 (2), step 2: the timing proposals applied automatically - only after the sysop's release and inside his limits
(user 25.12.; coordination 28.12.: factory off, limits are a must, at most one change per value and hour, every
change logged and undoable).

Per port (port config, B-0141 everything settable, sending nothing extra):
    parm_timing_auto                     False   the automatic for this port (factory off)
    parm_timing_auto_<key>_min / _max    -1      limits per value (txd, t1_min, maxframe); -1 = none: that value
                                                 is never changed automatically

Only the values of the port's own form (AUTO_KEYS: parm_TXD, parm_T1_min, parm_MaxFrame): they take effect for the
next link (a link reads the port config when it is built), nothing is sent to the TNC. Persistence, slottime and
TXDELAY live in the KISS settings and go to the TNC: never automatic, they stay proposals. A row whose own automatic
is on (Maxframe auto) is left alone.

A round (step(), every ROUND_S from the service thread): advise() per port with the automatic on; a proposal is
clamped to the limits; it is written when it differs from the current value and its value has not changed within
MIN_GAP_S (an undo counts as a change). Written with POPT_CFG.set_port_CFG_fm_id + save_PORT_CFG_to_file. Each
change goes to the PoPT log (INFO) and to the change log of the port (CHANGES_MAX, memory): undo(port, index) sets
the old value back. Tk-free, Python >= 3.8.
"""
import contextlib
import threading
import time
from collections import deque
from typing import Callable, Dict, List, Optional, Tuple

from cfg.logger_config import logger
from core.ext_process import timing_advice as ta

AUTO_KEY = 'parm_timing_auto'
LIMIT_PREFIX = 'parm_timing_auto_'           # + '<row key>_min' / '_max'
AUTO_KEYS = ('txd', 't1_min', 'maxframe')
MIN_GAP_S = 3600.0          # at most one change per value and hour
ROUND_S = 300.0             # a round every 5 minutes
CHANGES_MAX = 100           # change log entries kept per port

# hard bounds of the values themselves (a limit outside them is cut to them): the form's own ranges
HARD = {'txd': (0, 10000), 't1_min': (500, 60000), 'maxframe': (1, 7)}


def limits_of(port_cfg: dict) -> Dict[str, Tuple[int, int]]:
    """ the sysop's limits per row key from parm_timing_auto_<key>_min / _max: only both set (ints >= 0,
        low <= high), cut to HARD; -1 or anything else = no limit = this value is never changed """
    out = {}
    if not isinstance(port_cfg, dict):
        return out
    for key in AUTO_KEYS:
        low, high = port_cfg.get(f'{LIMIT_PREFIX}{key}_min'), port_cfg.get(f'{LIMIT_PREFIX}{key}_max')
        if type(low) is not int or type(high) is not int or low < 0 or high < 0 or low > high:
            continue
        hard_low, hard_high = HARD[key]
        low, high = max(low, hard_low), min(high, hard_high)
        if low <= high:
            out[key] = (low, high)
    return out


def plan(port_cfg: dict, rows: List[dict], last_change: Dict[str, float], now: float) -> List[dict]:
    """ the changes of one round for one port (pure): [{key, cfg_key, old, new, why}] """
    if not isinstance(port_cfg, dict) or port_cfg.get(AUTO_KEY) is not True:
        return []
    limits = limits_of(port_cfg)
    out = []
    for row in rows:
        key = row.get('key')
        if key not in limits or row.get('state') != ta.STATE_PROPOSE or row.get('auto'):
            continue
        proposed = ta.auto_value(row)        # T1 and Maxframe: only a majority of calls (SECURITY>DIREWOLF-27)
        if type(proposed) is not int:
            continue
        low, high = limits[key]
        new = max(low, min(high, proposed))
        old = row.get('current')
        if new == old:
            continue
        if now - last_change.get(key, -MIN_GAP_S - 1.0) < MIN_GAP_S:
            continue
        out.append({'key': key, 'cfg_key': row['cfg_key'], 'old': old, 'new': new, 'why': row.get('why')})
    return out


class TimingAuto:
    """ the automatic for all ports; collect(port_id) -> rows of timing_advice (live data), cfg: POPT_CFG-like """

    def __init__(self, cfg, collect: Callable[[int], Optional[List[dict]]], clock: Callable[[], float] = time.time,
                 save: Optional[Callable[[], None]] = None):
        self._cfg = cfg
        self._collect = collect
        self._clock = clock
        self._save = save if save is not None else getattr(cfg, 'save_PORT_CFG_to_file', None)
        self._lock = threading.Lock()
        self._last = {}             # (port, key) -> time of the last change (also an undo)
        self._log = {}              # port -> deque of change entries
        self._stop = threading.Event()
        self._thread = None

    # ------------------------------------------------------------------ rounds
    def step(self) -> int:
        """ one round over all ports: the number of values changed """
        changed = 0
        for port_id, port_cfg in sorted((self._cfg.get_port_CFGs() or {}).items()):
            if not isinstance(port_cfg, dict) or port_cfg.get(AUTO_KEY) is not True:
                continue
            try:
                rows = self._collect(port_id)
            except Exception as ex:     # live data of one port: a fault there costs only this port's round
                logger.warning(f"Timing auto: port {port_id}: no data ({ex!r})")
                continue
            if not rows:
                continue
            now = self._clock()
            with self._lock:
                last = {k: t for (p, k), t in self._last.items() if p == port_id}
            for change in plan(port_cfg, rows, last, now):
                if self._write(port_id, change['cfg_key'], change['old'], change['new']):
                    self._note(port_id, change, now, undo=False)
                    changed += 1
        return changed

    def _write(self, port_id: int, cfg_key: str, old, new) -> bool:
        # read, compare and write in one step under the config lock (RLock of Main_CFG, the one every config
        # writer takes): without it a save of the settings window between the read and the write was lost -
        # this copy of the whole port config would overwrite it (lost update, R75 check)
        lock = getattr(self._cfg, '_cfg_lock', None) or contextlib.nullcontext()
        with lock:
            cfg = dict(self._cfg.get_port_CFG_fm_id(port_id) or {})
            if not cfg or cfg.get(cfg_key) != old:
                return False        # changed meanwhile (settings window, console): never over the sysop's value
            cfg[cfg_key] = new
            if not self._cfg.set_port_CFG_fm_id(port_id, cfg):
                return False
        if callable(self._save):
            try:
                self._save()
            except Exception as ex:
                logger.error(f"Timing auto: port {port_id}: config not saved: {ex!r}")
        return True

    def _note(self, port_id: int, change: dict, now: float, undo: bool):
        entry = {'t': now, 'key': change['key'], 'cfg_key': change['cfg_key'], 'old': change['old'],
                 'new': change['new'], 'why': change.get('why'), 'undo': undo, 'undone': False}
        with self._lock:
            self._last[(port_id, change['key'])] = now
            self._log.setdefault(port_id, deque(maxlen=CHANGES_MAX)).append(entry)
        what = 'undo' if undo else 'set'
        logger.info(f"Timing auto: port {port_id}: {change['cfg_key']} {change['old']} -> {change['new']} ({what}"
                    f"{', ' + str(change['why']) if change.get('why') else ''})")

    # ------------------------------------------------------------------ log and undo
    def changes(self, port_id: int) -> List[dict]:
        with self._lock:
            return [dict(e) for e in self._log.get(port_id, ())]

    def undo(self, port_id: int, index: int) -> bool:
        """ the old value of change number index (of changes()) back; False if it is undone already, not an
            automatic change, or the value was changed since (by hand: never overwritten) """
        with self._lock:
            log = self._log.get(port_id)
            if not log or not 0 <= index < len(log):
                return False
            entry = log[index]
            if entry['undo'] or entry['undone']:
                return False
        if not self._write(port_id, entry['cfg_key'], entry['new'], entry['old']):
            return False
        with self._lock:
            entry['undone'] = True
        self._note(port_id, {'key': entry['key'], 'cfg_key': entry['cfg_key'], 'old': entry['new'],
                             'new': entry['old'], 'why': 'undo'}, self._clock(), undo=True)
        return True

    # ------------------------------------------------------------------ thread
    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='timing-auto', daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.wait(ROUND_S):
            try:
                self.step()
            except Exception as ex:
                logger.error(f"Timing auto: round failed: {ex!r}", exc_info=True)

    def stop(self, timeout: float = 2.0):
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout)


# ---------------------------------------------------------------------- settings dialog (Tk-free part)
def form_from_cfg(port_cfg: dict) -> dict:
    """ the dialog's fields: {'on': bool, '<key>_min': text, '<key>_max': text}; -1 / missing shows as '' """
    cfg = port_cfg if isinstance(port_cfg, dict) else {}
    form = {'on': cfg.get(AUTO_KEY) is True}
    for key in AUTO_KEYS:
        for end in ('min', 'max'):
            value = cfg.get(f'{LIMIT_PREFIX}{key}_{end}', -1)
            form[f'{key}_{end}'] = str(value) if type(value) is int and value >= 0 else ''
    return form


def collect_form(form: dict) -> Tuple[dict, List[Tuple[str, tuple]]]:
    """ dialog fields -> ({port config key: value}, errors [(row key, (low, high))]). Empty = -1 (no limit); a row
        needs both limits or none, each an int in HARD, lowest <= highest. With errors nothing may be stored """
    values = {AUTO_KEY: form.get('on') is True}
    errors = []
    for key in AUTO_KEYS:
        texts = [str(form.get(f'{key}_{end}', '') or '').strip() for end in ('min', 'max')]
        if texts == ['', '']:
            pair = (-1, -1)
        else:
            try:
                pair = tuple(int(t, 10) for t in texts)
            except ValueError:
                pair = None
            hard_low, hard_high = HARD[key]
            if pair is None or not all(hard_low <= v <= hard_high for v in pair) or pair[0] > pair[1]:
                errors.append((key, HARD[key]))
                continue
        values[f'{LIMIT_PREFIX}{key}_min'], values[f'{LIMIT_PREFIX}{key}_max'] = pair
    return values, errors
