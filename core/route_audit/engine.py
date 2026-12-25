"""
    PoPT - route audit engine (PRIO 73 R6, planung/ROUTEN_AUDIT/PLAN.md §5.1, spec doc/specs/route_audit_spec.txt
    section 6). Collects routes() and facts() of every route provider of the statistics hub, runs the rules
    (core/route_audit/rules.py), keeps the hidden suggestions.

    Hub thread only (hub.cached('suggestions', ...)); throttled to one run per THROTTLE_S unless forced (opening
    the tab 'suggestions'). Hidden: {id: [until, basis signature]} - a suggestion stays hidden HIDE_DAYS days or
    until its basis changes (user decision F4). The hidden map is stored through load()/save() callables
    (route_audit_cfg['hidden'], DEV-Config); without them it lives in memory only.
    Read only in R6: the engine changes nothing outside its hidden map. Core module: no Tk, Python >= 3.8.
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.route_audit import rules as rl

THROTTLE_S = 300.0
HIDE_DAYS = 30
# route_audit_cfg is written by two ways: the hidden suggestions (save of get_engine) and the thresholds
# (core/routing/admin.audit_set / audit_store). Each reads, merges and sets the whole section - under this lock,
# so neither loses the other's change (SECURITY>NETROM-21 K2)
CFG_LOCK = threading.RLock()
HIDDEN_MAX = 2000
AREA = 'routes'


class RouteAuditEngine:
    def __init__(self, hub, cfg=None, load=None, save=None, clock=time.time, rules=rl.RULES):
        self._hub = hub
        self._cfg = dict(cfg or {})
        self._load, self._save = load, save
        self._clock = clock
        self._rules = rules
        self._lock = threading.Lock()
        self._last = None               # (time, [Suggestion]) of the last run
        self._hidden = None             # loaded on first use
        self.errors = 0

    # ---------------------------------------------------------------- settings
    def configure(self, cfg):
        with self._lock:
            self._cfg = dict(cfg or {})
            self._last = None

    def settings(self) -> dict:
        return rl.settings(self._cfg)

    # ---------------------------------------------------------------- hidden
    def _hidden_map(self) -> dict:
        if self._hidden is None:
            raw = {}
            if self._load is not None:
                try:
                    raw = self._load() or {}
                except Exception:           # storage of another owner: never stop the window
                    logger.warning('Route audit: hidden suggestions not readable', exc_info=True)
            hidden = {}
            if isinstance(raw, dict):
                for sid, val in raw.items():
                    if isinstance(val, (list, tuple)) and len(val) == 2:
                        try:
                            hidden[str(sid)] = [float(val[0]), str(val[1])]
                        except (TypeError, ValueError):
                            continue
            self._hidden = hidden
        return self._hidden

    def _store(self):
        if self._save is None:
            return
        try:
            self._save({k: list(v) for k, v in self._hidden.items()})
        except Exception:                   # storage of another owner: logged, kept in memory
            log_throttled(logger, logging.WARNING, ('route_audit', 'save'),
                          'Route audit: hidden suggestions not saved', exc_info=True)

    def hide(self, suggestion, days: int = HIDE_DAYS) -> bool:
        """ hide one suggestion for days days or until its basis changes """
        if not isinstance(suggestion, rl.Suggestion):
            return False
        now = self._clock()
        with self._lock:
            hidden = self._hidden_map()
            hidden[suggestion.id] = [now + max(1, int(days)) * rl.DAY, suggestion.basis_sig]
            if len(hidden) > HIDDEN_MAX:
                for sid in sorted(hidden, key=lambda k: hidden[k][0])[:len(hidden) - HIDDEN_MAX]:
                    del hidden[sid]
            self._store()
        return True

    def unhide(self, suggestion_id: str) -> bool:
        with self._lock:
            hidden = self._hidden_map()
            if suggestion_id not in hidden:
                return False
            del hidden[suggestion_id]
            self._store()
        return True

    def is_hidden(self, suggestion, now=None) -> bool:
        now = self._clock() if now is None else now
        entry = self._hidden_map().get(suggestion.id)
        return bool(entry) and entry[0] > now and entry[1] == suggestion.basis_sig

    def _prune(self, now):
        hidden = self._hidden_map()
        old = [sid for sid, (until, _sig) in hidden.items() if until <= now]
        for sid in old:
            del hidden[sid]
        if old:
            self._store()

    # ---------------------------------------------------------------- run
    def collect(self, now: float) -> dict:
        """ {route_kind: {'routes': rows, 'facts': dict}} of the available route providers """
        data = {}
        start = now - self.settings()['window_days'] * rl.DAY
        for desc in self._hub.providers():
            if desc.get('area') != AREA or not desc.get('available'):
                continue
            prov = self._hub.get_provider(desc['id'])
            kind = getattr(prov, 'route_kind', '')
            if not kind:
                continue
            table = self._hub.routes(desc['id'], start, now)
            facts = self._hub._call(prov, 'facts') if hasattr(prov, 'facts') else None
            entry = data.setdefault(kind, {'routes': [], 'facts': {}})
            if table is None or (hasattr(prov, 'facts') and facts is None):
                entry['incomplete'] = True      # no answer in time: suggestions() keeps the last ones
            entry['routes'].extend(list(getattr(table, 'rows', None) or []))
            if isinstance(facts, dict):
                entry['facts'].update(facts)
        return data

    def _rule_failed(self, name, exc):
        self.errors += 1
        log_throttled(logger, logging.WARNING, ('route_audit', 'rule', name),
                      f'Route audit: rule {name} failed: {exc!r}')

    def suggestions(self, force: bool = False, with_hidden: bool = False) -> dict:
        """ {'time', 'open': [Suggestion], 'hidden': [Suggestion] (only with_hidden), 'counts': {risk: n}} """
        now = self._clock()
        with self._lock:
            last = self._last
            cfg = dict(self._cfg)
        if force or last is None or now - last[0] >= THROTTLE_S:
            data = self.collect(now)
            found = rl.evaluate(data, now, cfg, self._rules, self._rule_failed)
            gaps = {kind for kind, entry in data.items() if entry.get('incomplete')}
            if gaps and last is not None:
                # a provider without an answer (NET/ROM snapshot not ready) must not empty its suggestions
                found = [s for s in found if s.kind not in gaps] + [s for s in last[1] if s.kind in gaps]
                found.sort(key=lambda s: (rl.RISK_ORDER.get(s.risk, 9), s.rule, s.id))
            last = (now, found)
            with self._lock:
                self._last = last
                self._prune(now)
        with self._lock:
            open_, hidden = [], []
            for sug in last[1]:
                (hidden if self.is_hidden(sug, now) else open_).append(sug)
        counts = {}
        for sug in open_:
            counts[sug.risk] = counts.get(sug.risk, 0) + 1
        out = {'time': last[0], 'open': open_, 'counts': counts}
        if with_hidden:
            out['hidden'] = hidden
        return out


def get_engine(hub):
    """ the engine of a hub, created on first use with route_audit_cfg (thresholds, hidden) """
    engine = getattr(hub, 'route_audit', None)
    if engine is None:
        load = save = None
        cfg = {}
        try:
            from cfg.popt_config import POPT_CFG
            stored = POPT_CFG.get_CFG_by_key('route_audit_cfg')
            if isinstance(stored, dict):
                cfg = dict(stored)

                def load():
                    return dict((POPT_CFG.get_CFG_by_key('route_audit_cfg') or {}).get('hidden') or {})

                def save(hidden):
                    with CFG_LOCK:
                        cur = dict(POPT_CFG.get_CFG_by_key('route_audit_cfg') or {})
                        cur['hidden'] = hidden
                        POPT_CFG.set_CFG_by_key('route_audit_cfg', cur)
        except ImportError:
            pass                                    # tree without the config: memory only
        engine = RouteAuditEngine(hub, cfg, load=load, save=save)
        hub.route_audit = engine
    return engine
