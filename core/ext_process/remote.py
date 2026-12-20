"""
Remote control of managed external programs (DEV-Direwolf S5, plan P-11).

Thin Tk-free layer between the ExtProcessManager and the remote front ends
(PRP admin ops, CLI command). It does NOT check rights: the caller (PRP,
CLI) must have checked sysop/admin before calling. What it guarantees:

  * only list/status and start/stop/restart by name - paths, argv, conf and
    all other settings can never be changed from here (P-11);
  * status dicts carry no paths: only a fixed set of fields, free texts
    (note, last_error) are cleaned of anything that looks like a path and
    shortened;
  * start/stop/restart never block the caller: they run in a worker thread,
    the answer is 'started' at once, the result shows in the next status.
    One action per instance at a time ('busy' otherwise).

Answers of the control calls are the RESULT_* strings below (stable, used by
PRP/CLI). get_remote(manager) gives one shared facade per manager, so PRP and
CLI see the same 'busy' state.
"""
import re
import threading
import weakref
from typing import Callable, Dict, List, Optional

from cfg.logger_config import logger

RESULT_STARTED = 'started'
RESULT_UNKNOWN = 'unknown'      # no instance of that name
RESULT_BUSY    = 'busy'         # an action for this instance is still running
RESULT_NO_MGR  = 'unavailable'  # no process manager (PoPT without ext_process)

ACTIONS = ('start', 'stop', 'restart')

STATUS_FIELDS = ('name', 'profile', 'state', 'own', 'ready', 'pid', 'leftover_pid', 'uptime', 'restarts',
                 'next_restart_in', 'last_rc', 'note', 'last_error')
TEXT_MAX = 80                   # characters kept of note / last_error
NAME_MAX = 64

_QUOTED_RE = re.compile(r"""(['"]).*?\1""")
_PATHLIKE_RE = re.compile(r"""\S*[/\\]\S*""")
_SPACES_RE = re.compile(r'\s+')


def clean_text(text, limit: int = TEXT_MAX) -> str:
    """ Removes quoted parts and path-like tokens (anything with / or \\),
    shortens to limit characters. '[Errno 2] No such file: '/x/y'' -> '[Errno 2] No such file:' """
    if not text:
        return ''
    out = _QUOTED_RE.sub('', str(text))
    out = _PATHLIKE_RE.sub('', out)
    out = _SPACES_RE.sub(' ', out).strip()
    if len(out) > limit:
        out = out[:max(0, limit - 3)].rstrip() + '...'
    return out


def filter_status(snap: dict) -> dict:
    """ Remote-safe copy of an instance snapshot (fixed fields, no paths) """
    out = {}
    for key in STATUS_FIELDS:
        val = snap.get(key)
        if key in ('note', 'last_error'):
            val = clean_text(val)
        elif key in ('uptime', 'next_restart_in') and val is not None:
            try:
                val = round(float(val), 1)
            except (TypeError, ValueError):
                val = None
        out[key] = val
    return out


def _default_spawn(target: Callable[[], None], name: str):
    th = threading.Thread(target=target, name=f'ext_process-remote-{name}', daemon=True)
    th.start()
    return th


class ExtProcessRemote:
    """ Remote facade for one ExtProcessManager (or None). """

    def __init__(self, manager, spawn: Optional[Callable] = None):
        self._mgr = manager
        self._spawn = spawn or _default_spawn
        self._lock = threading.Lock()
        self._busy = set()      # names with an action in progress

    @property
    def available(self) -> bool:
        return self._mgr is not None

    def resolve_name(self, text) -> Optional[str]:
        """ Instance name for user input: exact, else one case-insensitive match. Never a path. """
        if self._mgr is None or not isinstance(text, str) or not text or len(text) > NAME_MAX:
            return None
        names = self._mgr.get_names()
        if text in names:
            return text
        hits = [n for n in names if n.casefold() == text.casefold()]
        return hits[0] if len(hits) == 1 else None

    def _known(self, name) -> bool:
        if self._mgr is None or not isinstance(name, str) or not name or len(name) > NAME_MAX:
            return False
        return name in self._mgr.get_names()

    # == Read
    def list_status(self) -> List[dict]:
        if self._mgr is None:
            return []
        out = []
        for snap in self._mgr.snapshot():
            st = filter_status(snap)
            st['busy'] = self.is_busy(st.get('name'))
            out.append(st)
        return sorted(out, key=lambda d: str(d.get('name')))

    def status(self, name) -> Optional[dict]:
        if not self._known(name):
            return None
        for st in self.list_status():
            if st.get('name') == name:
                return st
        return None

    def is_busy(self, name) -> bool:
        with self._lock:
            return name in self._busy

    # == Control
    def control(self, action: str, name) -> str:
        """ action in ACTIONS. Returns RESULT_* at once, the work runs in a thread. """
        if action not in ACTIONS:
            raise ValueError(f'unknown action {action!r}')
        if self._mgr is None:
            return RESULT_NO_MGR
        if not self._known(name):
            return RESULT_UNKNOWN
        with self._lock:
            if name in self._busy:
                return RESULT_BUSY
            self._busy.add(name)
        func = getattr(self._mgr, action)

        def _run():
            try:
                res = func(name)
                logger.info(f"ExtProc {name}: remote {action} -> {res}")
            except Exception as ex:
                logger.error(f"ExtProc {name}: remote {action} failed: {ex}")
            finally:
                with self._lock:
                    self._busy.discard(name)
        try:
            self._spawn(_run, name)
        except Exception as ex:
            with self._lock:
                self._busy.discard(name)
            logger.error(f"ExtProc {name}: remote {action}: no worker thread: {ex}")
            raise
        return RESULT_STARTED

    def start(self, name) -> str:
        return self.control('start', name)

    def stop(self, name) -> str:
        return self.control('stop', name)

    def restart(self, name) -> str:
        return self.control('restart', name)


_REMOTES = weakref.WeakKeyDictionary()
_REMOTES_LOCK = threading.Lock()


def get_remote(manager) -> ExtProcessRemote:
    """ The shared ExtProcessRemote of a manager (None -> an 'unavailable' facade) """
    if manager is None:
        return ExtProcessRemote(None)
    with _REMOTES_LOCK:
        rem = _REMOTES.get(manager)
        if rem is None:
            rem = ExtProcessRemote(manager)
            _REMOTES[manager] = rem
        return rem


def _fmt_secs(val) -> str:
    if val is None:
        return '-'
    val = int(val)
    if val >= 3600:
        return f'{val // 3600}h{(val % 3600) // 60:02d}m'
    if val >= 60:
        return f'{val // 60}m{val % 60:02d}s'
    return f'{val}s'


def format_status_lines(stats: List[dict], width: int = 79) -> List[str]:
    """ Plain ASCII lines for a terminal (CLI): one header, one line per instance,
    a second line for note / error / next restart when there is one. """
    if not stats:
        return ['no managed programs']
    lines = [f"{'Name':<16} {'State':<9} {'PID':>7} {'Up':>7} {'Rst':>4} Rdy"]
    for st in stats:
        pid = st.get('pid')
        state = str(st.get('state') or '-')
        if st.get('busy'):
            state = state[:8] + '*'
        lines.append(f"{str(st.get('name'))[:16]:<16} {state[:9]:<9} "
                     f"{(str(pid) if pid else '-'):>7} {_fmt_secs(st.get('uptime') or None):>7} "
                     f"{int(st.get('restarts') or 0):>4} {'yes' if st.get('ready') else 'no'}")
        extra = []
        if st.get('next_restart_in') is not None:
            extra.append(f"restart in {_fmt_secs(st['next_restart_in'])}")
        if st.get('last_error'):
            extra.append(f"error: {st['last_error']}")
        elif st.get('note'):
            extra.append(st['note'])
        if extra:
            lines.append(('  ' + '; '.join(extra))[:width])
    return lines
