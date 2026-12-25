"""Direwolf monitor in the main window - Tk-free model (sketch DEV-Direwolf planung/DW_MONITOR_SKIZZE.md, R40).

Shows the output (stdout/stderr) of the programs PoPT starts itself (core/ext_process). For now the choice lists
Dire Wolf instances only (profile 'direwolf'); the model itself works for every managed program.

* Choice: one entry per instance; several ports on one instance (multi-channel) share the entry.
* Fetch: only new lines (manager.get_log_since), at most FETCH_MAX per poll, so the Tk thread never blocks long.
  Lines the ring of the core dropped become one 'skipped' line.
* Display: at most max_lines (default 1000, adjustable); the view deletes TRIM_BLOCK lines at the top at once.
* Levels: from the core (info/warn/err/popt); warnings and errors get a sign as well, colour is never the only hint.
* Restart: a separator line per start of the program, counters for warnings/errors start again; old lines stay.
* Foreign instance (not started by PoPT): no output for PoPT, one note line.
* The monitor only shows; start/stop stay in the port settings (P-11).

The view (Tk) calls poll() from after() in the Tk thread and appends the returned lines; nothing here touches Tk.
"""
import time
from typing import Callable, Dict, List, NamedTuple, Optional

from core.ext_process.ext_const import (LEVEL_ERR, LEVEL_INFO, LEVEL_POPT, LEVEL_WARN, STATE_CRASHED,
                                        STATE_EXITED, STATE_FAILED, STATE_FOREIGN, STATE_GIVEN_UP, STATE_RUNNING,
                                        STATE_STARTING, STATE_STOPPED, STATE_STOPPING)

PROFILES = ('direwolf',)            # which programs the choice offers (sketch §9: Dire Wolf only for now)
POLL_MS = 500
FETCH_MAX = 200                     # lines per poll
TRIM_BLOCK = 100                    # lines the view deletes at the top at once
LINES_DEFAULT = 1000
LINES_MIN = 200
LINES_MAX = 10000

# kinds of display lines
KIND_LINE = 'line'
KIND_START = 'start'                # separator: the program started (again)
KIND_END = 'end'                    # separator: the program ended
KIND_SKIPPED = 'skipped'            # the core ring dropped lines before they were fetched
KIND_NOTE = 'note'                  # hint of the monitor itself (foreign instance, nothing chosen)

SIGNS = {LEVEL_ERR: '✖ ', LEVEL_WARN: '⚠ '}
# start of the core's own lines (manager._spawn / _check_exit); test_dw_monitor_model checks them against the core
POPT_START = '[PoPT] started'
POPT_END = '[PoPT] process ended'
SEP = '─' * 3

# state dot: colour key for the view (theme decides the real colour)
DOT_OK, DOT_WAIT, DOT_BAD, DOT_OFF = 'ok', 'wait', 'bad', 'off'
_DOTS = {STATE_RUNNING: DOT_OK, STATE_STARTING: DOT_WAIT, STATE_STOPPING: DOT_WAIT,
         STATE_CRASHED: DOT_BAD, STATE_GIVEN_UP: DOT_BAD, STATE_FAILED: DOT_BAD,
         STATE_STOPPED: DOT_OFF, STATE_EXITED: DOT_OFF, STATE_FOREIGN: DOT_OFF}

# keys in the gui config block of the main window (own prefix, GUI>DIREWOLF-5). Open/closed and the height belong
# to the pane (guiCL_pane.FoldPane, DEV-GUI); this model keeps the chosen instance and the display limit only.
CFG_KEY = 'gui_parm_dwmon_instance'
CFG_LINES = 'gui_parm_dwmon_lines'


# texts of the model; the view passes a lookup into the string table (keys dwmon_*, cfg/string_tab_direwolf.py),
# these English texts are the fallback (tests, no string table)
TEXTS = {
    'dwmon_skipped': '\u2026 {} lines skipped',
    'dwmon_unknown': 'instance not found',
    'dwmon_foreign': 'instance runs outside PoPT - no output',
    'dwmon_start': 'start {} \u00b7 {}',
    'dwmon_restart_in': 'restart in {} s',
    'dwmon_st_stopped': 'stopped',
    'dwmon_st_starting': 'starting',
    'dwmon_st_running': 'running',
    'dwmon_st_stopping': 'stopping',
    'dwmon_st_exited': 'ended',
    'dwmon_st_crashed': 'crashed',
    'dwmon_st_given_up': 'given up',
    'dwmon_st_foreign': 'foreign',
    'dwmon_st_failed': 'failed',
}


class Choice(NamedTuple):
    key: str            # instance name
    label: str          # 'P3 DW-2m' or 'dw1: P3, P4'
    ports: tuple        # port ids using the instance
    dot: str            # DOT_*


class MonLine(NamedTuple):
    kind: str           # KIND_*
    level: str          # LEVEL_* (tag in the view)
    text: str           # already with sign / separator


class HeaderItem(NamedTuple):
    key: str
    text: str
    drop: int           # fit rule: higher numbers go first when the line is too narrow; 0 = never


def clamp_lines(value) -> int:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return LINES_DEFAULT
    return max(LINES_MIN, min(LINES_MAX, value))


def dot_of(state: Optional[str]) -> str:
    return _DOTS.get(state or '', DOT_OFF)


def build_choices(port_cfgs: Dict[int, dict], snapshots: List[dict], profiles=PROFILES) -> List[Choice]:
    """ One choice per managed instance of the given profiles that a port uses, sorted by first port """
    snaps = {s.get('name'): s for s in snapshots or [] if isinstance(s, dict)}
    ports_of: Dict[str, list] = {}
    names: Dict[int, str] = {}
    for pid, cfg in sorted((port_cfgs or {}).items()):
        if not isinstance(cfg, dict):
            continue
        inst = cfg.get('parm_ext_instance', '') or ''
        snap = snaps.get(inst)
        if not inst or snap is None or snap.get('profile') not in profiles:
            continue
        ports_of.setdefault(inst, []).append(pid)
        names[pid] = str(cfg.get('parm_PortName', '') or '')
    res = []
    for inst, ports in ports_of.items():
        if len(ports) == 1:
            label = f"P{ports[0]} {names[ports[0]]}".strip()
        else:
            label = f"{inst}: " + ', '.join(f"P{p}" for p in ports)
        res.append(Choice(inst, label, tuple(ports), dot_of(snaps[inst].get('state'))))
    res.sort(key=lambda c: c.ports[0])
    return res


def default_choice(choices: List[Choice], current_port: Optional[int] = None, last_key: str = '') -> str:
    """ Instance of the current channel's port, else the last one chosen, else the first; '' = none """
    for c in choices:
        if current_port is not None and current_port in c.ports:
            return c.key
    for c in choices:
        if c.key == last_key:
            return c.key
    return choices[0].key if choices else ''


def fmt_uptime(seconds: float) -> str:
    s = int(max(0.0, seconds or 0.0))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} m {s % 60} s"
    return f"{s // 3600} h {(s % 3600) // 60} m"


class DwMonitorModel:
    def __init__(self, max_lines: int = LINES_DEFAULT, clock: Callable[[], float] = time.time,
                 text: Optional[Callable[[str], str]] = None):
        self.max_lines = clamp_lines(max_lines)
        self._text = text
        self._clock = clock
        self.key = ''
        self.paused = False
        self._reset_view()

    def tr(self, key: str, *args) -> str:
        """ text of key (string table if given, else TEXTS), formatted with args """
        raw = ''
        if self._text is not None:
            try:
                raw = self._text(key) or ''
            except Exception:   # missing key / language in the string table: the English fallback below
                raw = ''
        raw = raw or TEXTS.get(key, key)
        try:
            return raw.format(*args) if args else raw
        except (IndexError, KeyError, ValueError):
            return TEXTS.get(key, key).format(*args) if args else raw

    def state_text(self, state: Optional[str]) -> str:
        return self.tr(f"dwmon_st_{state or STATE_STOPPED}")

    # == state of the view
    def _reset_view(self):
        self._seq = 0
        self.shown = 0              # lines in the display
        self.warn = 0               # since the last start
        self.err = 0
        self._noted = False
        self.last_problem = None    # display line number (1-based, counted since the last clear) of the last warn/err
        self._total = 0             # lines appended since the last clear (for last_problem)

    def select(self, key: str) -> bool:
        """ Another instance: the view must clear its text. True if it changed. """
        if key == self.key:
            return False
        self.key = key or ''
        self._reset_view()
        return True

    def clear(self):
        """ [clear] only empties the display; fetching goes on after the last line already read """
        seq = self._seq
        self._reset_view()
        self._seq = seq

    def set_max_lines(self, value) -> int:
        self.max_lines = clamp_lines(value)
        return self.max_lines

    # == fetching
    def poll(self, manager, snapshot: Optional[dict] = None) -> List[MonLine]:
        """ New display lines of the chosen instance (empty while paused or nothing chosen) """
        if self.paused or not self.key or manager is None:
            return []
        sl = manager.get_log_since(self.key, self._seq, FETCH_MAX)
        if sl is None:
            return self._note(self.tr('dwmon_unknown'))
        out: List[MonLine] = []
        if sl.skipped:
            out.append(MonLine(KIND_SKIPPED, LEVEL_POPT, self.tr('dwmon_skipped', sl.skipped)))
        for e in sl.entries:
            if e.level == LEVEL_POPT and e.text.startswith(POPT_START):
                out.append(self._start_line(e.gen))
            out.append(self._line(e))
        self._seq = sl.next_seq
        if not out and snapshot is not None and snapshot.get('state') == STATE_FOREIGN and not self._noted \
                and self.shown == 0:
            return self._note(self.tr('dwmon_foreign'))
        return self._count(out)

    def _note(self, text: str) -> List[MonLine]:
        if self._noted:
            return []
        self._noted = True
        return self._count([MonLine(KIND_NOTE, LEVEL_POPT, text)])

    def _start_line(self, gen: int) -> MonLine:
        self.warn = self.err = 0
        stamp = time.strftime('%H:%M:%S', time.localtime(self._clock()))
        return MonLine(KIND_START, LEVEL_POPT, f"{SEP} {self.tr('dwmon_start', gen, stamp)} {SEP}")

    def _line(self, e) -> MonLine:
        if e.level == LEVEL_POPT and e.text.startswith(POPT_END):
            return MonLine(KIND_END, LEVEL_POPT, f"{SEP} {e.text} {SEP}")
        if e.level == LEVEL_WARN:
            self.warn += 1
        elif e.level == LEVEL_ERR:
            self.err += 1
        return MonLine(KIND_LINE, e.level, SIGNS.get(e.level, '') + e.text)

    def _count(self, out: List[MonLine]) -> List[MonLine]:
        for ln in out:
            self._total += 1
            if ln.kind == KIND_LINE and ln.level in (LEVEL_WARN, LEVEL_ERR):
                self.last_problem = self._total
        self.shown += len(out)
        return out

    def trim(self) -> int:
        """ Lines the view must delete at the top now (whole blocks; 0 = nothing) """
        over = self.shown - self.max_lines
        if over <= 0:
            return 0
        n = ((over + TRIM_BLOCK - 1) // TRIM_BLOCK) * TRIM_BLOCK
        n = min(n, self.shown)
        self.shown -= n
        return n

    def problem_line(self) -> Optional[int]:
        """ Display line (1-based) of the last warning/error still in the display, for 'jump there' """
        if self.last_problem is None:
            return None
        first = self._total - self.shown + 1
        if self.last_problem < first:
            return None
        return self.last_problem - first + 1

    # == header (one line, fit rule sketch §7)
    def header(self, snapshot: Optional[dict]) -> List[HeaderItem]:
        snap = snapshot or {}
        state = snap.get('state', STATE_STOPPED)
        items = [HeaderItem('dot', dot_of(state), 0), HeaderItem('state', self.state_text(state), 3)]
        if snap.get('pid'):
            items.append(HeaderItem('pid', f"PID {snap['pid']}", 2))
        if state in (STATE_RUNNING, STATE_STARTING) and snap.get('uptime'):
            items.append(HeaderItem('uptime', fmt_uptime(snap['uptime']), 1))
        if state == STATE_CRASHED and snap.get('next_restart_in') is not None:
            items.append(HeaderItem('restart', self.tr('dwmon_restart_in', int(snap['next_restart_in'])), 1))
        if self.warn or self.err:
            items.append(HeaderItem('problems', f"✖{self.err} ⚠{self.warn}", 0))
        return items

    # == grip of the closed pane (FoldPane.set_info, the pane shortens it)
    def grip_text(self, label: str, snapshot: Optional[dict]) -> str:
        """ Short state line for the grip: '<choice> <state>' plus the problem counters, e.g. 'P3 DW-2m running
            \u27161 \u26a02'. The colour key is dot_of(snapshot state). """
        snap = snapshot or {}
        parts = [p for p in (label, self.state_text(snap['state']) if snap.get('state') else '') if p]
        if self.err or self.warn:
            parts.append(f"\u2716{self.err} \u26a0{self.warn}")
        return ' '.join(parts)

    # == saved state (gui config block of the main window)
    def load(self, gui_cfg: Optional[dict]) -> str:
        """ Display limit from the config; returns the instance chosen last ('' = none) for default_choice() """
        cfg = gui_cfg if isinstance(gui_cfg, dict) else {}
        self.set_max_lines(cfg.get(CFG_LINES, LINES_DEFAULT))
        return str(cfg.get(CFG_KEY, '') or '')

    def save(self, gui_cfg: dict) -> dict:
        gui_cfg[CFG_KEY] = self.key
        gui_cfg[CFG_LINES] = self.max_lines
        return gui_cfg


__all__ = ['DwMonitorModel', 'Choice', 'MonLine', 'HeaderItem', 'build_choices', 'default_choice', 'clamp_lines',
           'dot_of', 'fmt_uptime', 'LEVEL_INFO', 'LEVEL_WARN', 'LEVEL_ERR', 'LEVEL_POPT']
