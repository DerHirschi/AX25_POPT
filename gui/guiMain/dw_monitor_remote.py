"""
The Direwolf monitor in the remote GUI (KOORDINATION>DIREWOLF-49, SECURITY>DIREWOLF-35): the remote GUI has no core of
its own (SECURITY-449), so this source stands where the local GUI hands the view the ExtProcessManager. It answers the
two calls the view and its model make - snapshot() and get_log_since(name, seq, limit) - from the station's core over
the query ext.instance (admin; the core masks secrets always and addresses without a gate). Without blocking: each
call starts at most one query_async per instance and gives back what the last answer brought; the first poll of an
instance gives no line, the next ones what came meanwhile. The instances are the ones the station's ports name
(parm_ext_instance in the main window's CfgMirror).
Only for the role admin (ext.instance is admin): below it nothing is asked - an operator or viewer login would only
spend its query rate on refusals. After a refused or lost answer an instance is not asked again for STATE_S.
Tk-free (the done calls come in the Tk thread from the collector), Python >= 3.8.
"""
import time
from typing import Callable, NamedTuple, Optional

QUERY = 'ext.instance'
STATE_S = 2.0           # the states of all instances (the dots of the choice) at most this often
LINES_MAX = 200         # lines per answer (the model fetches FETCH_MAX = 200 per poll)


class Entry(NamedTuple):
    seq: int
    gen: int
    level: str
    text: str


class Slice(NamedTuple):
    next_seq: int
    entries: tuple
    skipped: int
    reset: bool


def instance_names(port_cfgs) -> list:
    """ the instance names the ports name, sorted, each once """
    names = set()
    for cfg in (port_cfgs or {}).values():
        name = cfg.get('parm_ext_instance') if isinstance(cfg, dict) else None
        if isinstance(name, str) and name:
            names.add(name)
    return sorted(names)


class RemoteDwSource:
    """ snapshot() and get_log_since() of an ExtProcessManager, from the station over ext.instance """

    def __init__(self, ask: Callable, get_port_cfgs: Callable[[], dict], clock: Callable[[], float] = time.monotonic,
                 allowed: Callable[[], bool] = lambda: True):
        """ ask(query, done, /, **args) -> ticket: core_query_async of the main window (done(ok, error, value));
            query positional-only - args hold name= (the instance). allowed(): the login may ask (role admin),
            read at each call """
        self._ask = ask
        self._allowed = allowed
        self._quiet = {}            # name -> clock until which it is not asked (after a refusal)
        self._get_port_cfgs = get_port_cfgs
        self._clock = clock
        self._states = {}           # name -> the last state (dict) of the station
        self._state_at = None       # clock of the last round of state queries
        self._open = set()          # names with a log query in flight
        self._state_open = set()    # names with a state query in flight
        self._slices = {}           # name -> (seq asked for, Slice or None for 'no such instance')

    # ------------------------------------------------------------------ what the view asks
    def snapshot(self) -> list:
        if not self._may():
            return []
        now = self._clock()
        if self._state_at is None or now - self._state_at >= STATE_S:
            self._state_at = now
            for name in self._names():
                self._ask_state(name)
        return [dict(state) for _name, state in sorted(self._states.items()) if state]

    def get_log_since(self, name: str, seq: int = 0, limit: Optional[int] = None) -> Optional[Slice]:
        if not self._may():
            return Slice(int(seq), (), 0, False)
        got = self._slices.get(name)
        if got is not None and got[0] == seq:
            del self._slices[name]
            if got[1] is not None:
                self._ask_log(name, got[1].next_seq, limit)     # the model asks with this number next
            return got[1]
        self._slices.pop(name, None)            # an answer for an older number: the next one asks again
        self._ask_log(name, seq, limit)
        return Slice(int(seq), (), 0, False)

    # ------------------------------------------------------------------ queries
    def _may(self) -> bool:
        try:
            return bool(self._allowed())
        except Exception:       # no login yet: nothing asked
            return False

    def _quiet_now(self, name: str) -> bool:
        return self._clock() < self._quiet.get(name, 0.0)

    def _refused(self, name: str):
        self._quiet[name] = self._clock() + STATE_S

    def _names(self) -> list:
        try:
            return instance_names(self._get_port_cfgs())
        except Exception:       # port config being saved: no names this time
            return []

    def _ask_state(self, name: str):
        if name in self._state_open or self._quiet_now(name):
            return
        self._state_open.add(name)

        def done(ok, _error, value):
            self._state_open.discard(name)
            if not ok:
                self._refused(name)
            self._take_state(name, value if ok else None)
        if not self._send(done, name=name, lines=0):
            self._state_open.discard(name)

    def _ask_log(self, name: str, seq: int, limit: Optional[int]):
        if name in self._open or self._quiet_now(name):
            return
        self._open.add(name)
        lines = max(0, min(LINES_MAX, int(limit if limit is not None else LINES_MAX)))

        def done(ok, _error, value):
            self._open.discard(name)
            if not ok:
                self._refused(name)     # refused, lost or a timeout: asked again after STATE_S
                return
            self._take_state(name, value)
            self._slices[name] = (seq, self._slice(value))
        if not self._send(done, name=name, lines=lines, since=max(0, int(seq))):
            self._open.discard(name)

    def _send(self, done, **args) -> bool:
        try:
            return bool(self._ask(QUERY, done, **args))
        except Exception:       # no connection: nothing asked, the next poll tries again
            return False

    # ------------------------------------------------------------------ answers
    def _take_state(self, name: str, value):
        if isinstance(value, dict) and value.get('found') and isinstance(value.get('state'), dict):
            self._states[name] = dict(value['state'])
        elif isinstance(value, dict) and value.get('found') is False:
            self._states.pop(name, None)

    @staticmethod
    def _slice(value) -> Optional[Slice]:
        if not isinstance(value, dict) or not value.get('found'):
            return None
        sl = value.get('slice') if isinstance(value.get('slice'), dict) else {}
        entries = []
        for item in sl.get('entries') or ():
            try:
                seq, gen, level, text = item
                entries.append(Entry(int(seq), int(gen), str(level), str(text)))
            except (TypeError, ValueError):
                continue        # a broken entry: left out
        try:
            return Slice(int(sl.get('next_seq', 0)), tuple(entries), int(sl.get('skipped', 0)),
                         bool(sl.get('reset', False)))
        except (TypeError, ValueError):
            return None
