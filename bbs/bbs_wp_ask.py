"""
PRIO 153 T4 (bbs_netx.md 3.11.2, SECURITY>BBS-117 SOLL 2): PoPT asks a configured partner's WP server.

A run per partner: 'all' or a list of calls. 'All' at a PoPT partner starts with '?'; at an FBB partner (FBB 7.0.15
does not know '?' alone) at once with the patterns A* ? ... 9* ?. An answer of exactly ANSWER_FULL lines is cut: '?'
goes on with the patterns, a full pattern answer refines its prefix by one character (at most PREFIX_MAX before
'*'; a full answer of a 3-character prefix stays 'cut'). One open request per partner, at most OPEN_PARTNERS
partners with an open request at once; gap after an answer gap_h (1-168 h, default 6); no answer in NO_ANSWER_S:
'no answer', the next request. At most RUN_MAX requests a run; a new automatic run RUN_PAUSE_S after the last one
ended at the earliest (the sysop's button may start one before).

An answer counts only when it came in a forward session of the asked partner (session_call == partner), within
NO_ANSWER_S of the request, while the request is open; anything else is an ordinary update for the caller.

    WpAsk(data_dir, clock=time.time)
        start(partner, popt=False, calls=None, auto=False, gap_h=6) -> bool
        next_request(partner, popt=False) -> [line, ...] | None      the lines of the request PN due now
        answer_in(partner, session_call, calls) -> bool              the calls of the answer's lines
        cancel(partner) / restart(partner) / end(partner) / state(partner) -> dict | None

State: <data_dir>/bbs_wp_ask.json, mode 0600, written atomically, read at most STATE_MAX bytes; survives a restart.
"""
import json
import os
import string
import threading
import time

from cfg.logger_config import BBS_LOG

FILE = 'bbs_wp_ask.json'
STATE_MAX = 512 * 1024
ANSWER_FULL = 100
LINES_MAX = 100
PREFIX_MAX = 3
OPEN_PARTNERS = 2
NO_ANSWER_S = 7 * 86400
RUN_MAX = 200
RUN_PAUSE_S = 30 * 86400
GAP_H_DEFAULT, GAP_H_MIN, GAP_H_MAX = 6, 1, 168
CHARS = string.ascii_uppercase + string.digits
ALL_PATTERNS = [c + '*' for c in CHARS]


def _base(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def gap_hours(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not GAP_H_MIN <= value <= GAP_H_MAX:
        return GAP_H_DEFAULT
    return value


def _line(item: str) -> str:
    return '?' if item == '?' else f'{item} ?'


class WpAsk:
    def __init__(self, data_dir: str, clock=time.time):
        self._path = os.path.join(data_dir, FILE)
        self._clock = clock
        self._lock = threading.Lock()
        self._runs = self._load()

    # ------------------------------------------------------------------ file
    def _load(self) -> dict:
        try:
            if os.path.getsize(self._path) > STATE_MAX:
                BBS_LOG.warning(f"BBS: WP ask state {FILE} over {STATE_MAX} bytes: not read")
                return {}
            with open(self._path, encoding='utf-8') as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as ex:
            BBS_LOG.warning(f"BBS: WP ask state {FILE} not readable: {ex!r}")
            return {}
        runs = data.get('runs') if isinstance(data, dict) else None
        return {_base(k): v for k, v in runs.items() if isinstance(v, dict)} if isinstance(runs, dict) else {}

    def _save(self):
        tmp = self._path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                json.dump({'v': 1, 'runs': self._runs}, fh, separators=(',', ':'))
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._path)
        except OSError as ex:
            BBS_LOG.error(f"BBS: WP ask state {FILE} not written: {ex!r}")

    # ------------------------------------------------------------------ runs
    def _new_run(self, partner: str, popt: bool, calls, gap_h, now: float) -> dict:
        if calls is None:
            todo = ['?'] if popt else list(ALL_PATTERNS)
            kind = 'all'
        else:
            todo, kind = [], 'calls'
            for call in calls:
                call = _base(call)
                if call and call not in todo:
                    todo.append(call)
        old = self._runs.get(partner) or {}
        return dict(id=int(old.get('id', 0)) + 1, kind=kind, popt=bool(popt), start=now, todo=todo[:RUN_MAX * LINES_MAX],
                    calls=list(todo[:RUN_MAX * LINES_MAX]) if kind == 'calls' else [],
                    done={}, cut=[], open=None, next=0.0, requests=0, ended=0.0, gap_h=gap_hours(gap_h))

    def start(self, partner, popt=False, calls=None, auto=False, gap_h=GAP_H_DEFAULT) -> bool:
        """ a new run (the button; auto=True: only RUN_PAUSE_S after the last run ended); False: one runs already
            or the pause is not over """
        partner, now = _base(partner), self._clock()
        if not partner:
            return False
        with self._lock:
            run = self._runs.get(partner)
            if run and not run.get('ended'):
                return False
            if auto and run and now - float(run.get('ended') or 0) < RUN_PAUSE_S:
                return False
            self._runs[partner] = self._new_run(partner, popt, calls, gap_h, now)
            self._save()
        return True

    def restart(self, partner) -> bool:
        """ the run again from its start ('all': '?' / the patterns), at once """
        partner, now = _base(partner), self._clock()
        with self._lock:
            run = self._runs.get(partner)
            if not run:
                return False
            calls = None if run.get('kind') == 'all' else list(run.get('calls') or [])
            new = self._new_run(partner, run.get('popt', False), calls, run.get('gap_h'), now)
            self._runs[partner] = new
            self._save()
        return True

    def cancel(self, partner) -> bool:
        """ open requests dropped; a late answer reads as an ordinary update """
        partner, now = _base(partner), self._clock()
        with self._lock:
            run = self._runs.get(partner)
            if not run or run.get('ended'):
                return False
            run.update(todo=[], open=None, ended=now)
            self._save()
        return True

    end = cancel                # a deleted or switched-off partner ends its run

    def state(self, partner):
        with self._lock:
            run = self._runs.get(_base(partner))
            return json.loads(json.dumps(run)) if run else None

    def _open_count(self, now: float, but: str) -> int:
        return sum(1 for p, r in self._runs.items()
                   if p != but and r.get('open') and now - float(r['open'].get('sent', 0)) <= NO_ANSWER_S)

    def _expire(self, run: dict, now: float):
        """ an open request without an answer in NO_ANSWER_S: 'no answer' (-1), the next one """
        opened = run.get('open')
        if opened and now - float(opened.get('sent', 0)) > NO_ANSWER_S:
            for item in opened.get('items', []):
                run['done'][item] = -1          # no answer
            run['open'] = None
            return True
        return False

    def next_request(self, partner, popt=False):
        """ the request lines due now, or None (nothing due, open request, gap, 2 partners open, run over) """
        partner, now = _base(partner), self._clock()
        with self._lock:
            run = self._runs.get(partner)
            if not run or run.get('ended'):
                return None
            changed = self._expire(run, now)
            if run.get('open') or now < float(run.get('next') or 0):
                if changed:
                    self._save()
                return None
            if not run['todo'] or run['requests'] >= RUN_MAX:
                run.update(ended=now, todo=[] if run['requests'] >= RUN_MAX else run['todo'])
                self._save()
                return None
            if self._open_count(now, partner) >= OPEN_PARTNERS:
                if changed:
                    self._save()
                return None
            items, run['todo'] = run['todo'][:LINES_MAX], run['todo'][LINES_MAX:]
            run['open'] = dict(items=items, sent=now)
            run['requests'] += 1
            self._save()
        return [_line(i) for i in items]

    def answer_in(self, partner, session_call, calls) -> bool:
        """ an answer PN in a forward session: True when it belongs to the open request of `partner` """
        partner, now = _base(partner), self._clock()
        if _base(session_call) != partner:
            return False                    # From / R: naming the partner is not enough (SECURITY>BBS-117 SOLL 2)
        calls = [_base(c) for c in calls or () if _base(c)]
        with self._lock:
            run = self._runs.get(partner)
            if not run or run.get('ended') or not run.get('open'):
                return False
            if now - float(run['open'].get('sent', 0)) > NO_ANSWER_S:
                self._expire(run, now)
                self._save()
                return False
            self._take(run, run['open'].get('items', []), calls)
            run['open'] = None
            run['next'] = now + gap_hours(run.get('gap_h')) * 3600
            self._save()
        return True

    @staticmethod
    def _take(run: dict, items: list, calls: list):
        """ the answer's calls against the open items: counts, refinement, cut. Open patterns at most as many as the
            rest of the run can still send ((RUN_MAX - requests) * LINES_MAX); 'done' keeps the items with a hit or
            without an answer (-1) - an item answered with 0 lines is only counted, so the file stays small """
        todo, done = run['todo'], run['done']
        room = max(0, (RUN_MAX - int(run.get('requests', 0))) * LINES_MAX)
        known = set(todo) | set(done)
        full = []
        for item in items:
            if item == '?':
                n = len(calls)
            elif item.endswith('*'):
                n = sum(1 for c in calls if c.startswith(item[:-1]))
            else:
                n = int(item in calls)
            if n:
                done[item] = n
            run['zero'] = int(run.get('zero', 0)) + (0 if n else 1)
            if n >= ANSWER_FULL and (item == '?' or item.endswith('*')):
                full.append(item)
        dropped = 0
        for item in full:
            if item == '?':
                subs = list(ALL_PATTERNS)
            elif len(item) - 1 >= PREFIX_MAX:
                if item not in run['cut']:
                    run['cut'].append(item)         # shown: more than one answer holds
                continue
            else:
                subs = [item[:-1] + c + '*' for c in CHARS]
            for sub in subs:
                if sub in known:
                    continue
                if len(todo) >= room:
                    dropped += 1
                    continue
                todo.append(sub)
                known.add(sub)
        if dropped:
            run['dropped'] = int(run.get('dropped', 0)) + dropped
            BBS_LOG.info(f"BBS: WP ask: {dropped} patterns beyond what the run can still send ({RUN_MAX} requests)")
