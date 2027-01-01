"""The sources of the system schema live in the core (core/schema_sources.py, Fern-S2 order 8 o, DEV-Core
CORE>GUI-2-8): this module keeps the names for the windows and the detail views, and adds what only the window has.

- SchemaSources(core, cfg).collect(sec_snap=None): the core's, with the window's security lines (gui/security/model).
  Kept for the tests of the sources and the tools; the windows no longer read the core with it.
- FacadeSource(ui, owner): what the schema window and the side tab read (S2 facade): query schema.state (operator,
  DEV-Core). The security lines: from the answer's security_lines / security_system (DEV-Security's query
  security.lines, KOORDINATION>CORE-96 2, GUI-2-67), the sentences in the window's language (line_sentence,
  state_sentence); only without them from a security snapshot the security window already holds (sec_snap, SY4
  tab) with the core's security config - R67: DEV-Security's query security.cfg (admin, slow, no secret field),
  asked without waiting (core_query_then) over the owner's client and renewed every SEC_CFG_RENEW_S; never the
  GUI computer's POPT_CFG (with a remote GUI that was its file). Until the answer is there: no config ({}).
  Read only.
  Refused or failed: None, the frame keeps its last picture.
  PRIO 98 (R67): with an owner schema.state, bbs.mailsrv_state and aprs.srv_status are read once per open (that
  read waits), every later tick shows the last answer and asks again over query_async (RoundQuery); close().
  The mail servers (R63): query bbs.mailsrv_state (admin, DEV-BBS), only the fields the MAIL box shows
  (MAIL_FIELDS); refused or failed: no 'mail', so no box. The APRS server (R63): aprs.srv_status (operator,
  DEV-APRS), a line in the APRS-IS box and a line to security while it runs.
"""
import time
from collections.abc import Mapping

from core.ui_port.plain import thaw

import core.schema_sources as _core_sources  # noqa: F401  (tests patch _log_warning there)
from core.schema_sources import *  # noqa: F401,F403
from core.schema_sources import (Background, SchemaSources as _CoreSources, SEC_FIELDS, _as_count,  # noqa: F401
                                 _call, _log_source_error, _log_warning, _safe, converse_details, conn_input,
                                 lock_counts, map_path, routing_peers)


class SchemaSources(_CoreSources):
    def collect(self, sec_snap=None, sec_model=None) -> dict:
        if sec_model is None:
            from gui.security import model as sec_model
        return super().collect(sec_snap, sec_model)


def security_lines(sec_snap, cfg) -> tuple:
    """ (lines, state) of the schema's security box from a security snapshot (as SchemaSources._security); cfg:
    the security config itself (a mapping, the core's) or a config object with get_CFG_by_key """
    from gui.security import model as sec_model
    if not hasattr(sec_model, 'line_states'):
        return None, None
    snap = sec_snap or {}
    if isinstance(cfg, Mapping):
        sec_cfg = dict(cfg)
    else:
        sec_cfg = _call(cfg, 'get_CFG_by_key', 'security') if cfg is not None else None
    lines = [{key: x.get(key) for key in SEC_FIELDS} for x in sec_model.line_states(snap, sec_cfg or {})]
    state = _safe(sec_model.system_state, snap) if hasattr(sec_model, 'system_state') else None
    return lines, state


def facade_security(rows, system, now=None) -> tuple:
    """ (lines, state) of the schema's security box from security_lines / security_system of schema.state:
        the same sentences as security_lines() from the snapshot (line_sentence; state_sentence of the facts) """
    from gui.security import model as sec_model
    if not isinstance(rows, list):
        return None, None
    lines = []
    for row in rows:
        if isinstance(row, dict):
            row = dict(row, sentence=sec_model.line_sentence(row))
            lines.append({key: row.get(key) for key in SEC_FIELDS})
    state = _safe(_facts_state, system, now) if isinstance(system, dict) else None
    return lines, state


def _facts_state(facts: dict, now=None) -> tuple:
    """ (text, state) of core.security.lines.system_facts: state_sentence of the snapshot the facts stand for """
    import time
    from gui.security import model as sec_model
    now = now or time.time()
    status = {'running': bool(facts.get('running')), 'enabled': bool(facts.get('enabled')),
              'events_1h': facts.get('events_1h', 0), 'bans': facts.get('bans', 0),
              'notices_open': facts.get('notices_open', 0), 'load_problems': list(facts.get('load_failed') or [])}
    if facts.get('incoming'):
        status['incoming_mode'] = facts['incoming']
    snap = {'status': status, 'alerts': [{'t': now}] * int(facts.get('alerts_1h', 0) or 0),
            'bans': [{'start': facts['last_ban']}] if facts.get('last_ban') else []}
    return sec_model.state_sentence(snap, now)


MAIL_FIELDS = ('running', 'problem', 'bind', 'port', 'clients', 'logged_in', 'tls')


def facade_mail(ui):
    """ {'pop3'|'nntp'|'smtp': {MAIL_FIELDS}} of bbs.mailsrv_state, None when refused (operator) or failed """
    try:
        state = ui.query('bbs.mailsrv_state')
    except Exception:       # noqa: BLE001 - not admin / BBS module gone: no mail box
        return None
    return mail_of(state)


def mail_of(state):
    """ the MAIL box of an answer of bbs.mailsrv_state; None for a refusal / failure (no mapping) """
    if not isinstance(state, Mapping):         # the client hands it out frozen (MappingProxyType)
        return None
    return {name: {key: row[key] for key in MAIL_FIELDS if key in row}
            for name, row in state.items() if isinstance(row, Mapping)}


APRS_SRV_FIELDS = ('running', 'clients', 'exposure')


def facade_aprs_srv(ui):
    """ {APRS_SRV_FIELDS} of aprs.srv_status (operator, DEV-APRS; R63), None when refused or failed """
    try:
        state = ui.query('aprs.srv_status')
    except Exception:       # noqa: BLE001 - APRS area gone: no server line
        return None
    return aprs_srv_of(state)


def aprs_srv_of(state):
    """ the APRS server line of an answer of aprs.srv_status; None for a refusal / failure """
    if not isinstance(state, Mapping):
        return None
    return {key: state[key] for key in APRS_SRV_FIELDS if key in state}


# PRIO 98 (200 ms bar, R67): read every TICK by the window and the side tab - the first read waits (one per open),
# later ticks show the last answer and ask again over query_async (gui/guiMain/ui_round.py)
ROUND_QUERIES = ('schema.state', 'bbs.mailsrv_state', 'aprs.srv_status')
SEC_CFG_RENEW_S = 30.0      # the core's security config for the snapshot lines: asked again after this


class FacadeSource:
    """ source(sec_snap=None) -> inputs dict of gui/schema/model.py, over the S2 facade """

    def __init__(self, ui, owner=None):
        """ owner: the window whose main window's client answers security.cfg without waiting (None: no config
        for the snapshot lines) """
        self._ui = ui
        self._owner = owner
        self._failed = False
        self._sec_cfg = None            # the core's security config (security.cfg), None: not known
        self._sec_asked = 0.0           # monotonic time of the last ask; 0: none in flight / never
        self._sec_busy = False
        self._rounds = {}               # name -> RoundQuery (PRIO 98): only with an owner (its client answers)
        if owner is not None:
            from gui.guiMain.ui_round import RoundQuery
            for name in ROUND_QUERIES:
                # A15 (N165, R83): the first read waits neither (no box until the answer, the next TICK draws it)
                self._rounds[name] = RoundQuery(owner, name, ask=(lambda n=name: self._ask(n)),
                                                first_async=self.FIRST_ASYNC)

    FIRST_ASYNC = True              # A15; False: the first tick waits for its answers (tests of what follows them)

    def _ask(self, name):
        """ the waiting read (the client's query; raises when refused or not answered) """
        return self._ui.query(name)

    def _query(self, name):
        """ the answer of name: the first read waits (raises as ui.query), later ones are the last answer of a
        query_async round (raises RuntimeError with its text when that one failed); without owner: ui.query """
        rq = self._rounds.get(name)
        if rq is None:
            return self._ask(name)
        value = rq.get()
        if rq.error:
            raise RuntimeError(rq.error)
        return value

    def _part(self, name, shape):
        try:
            return shape(self._query(name))
        except Exception:       # noqa: BLE001 - refused (role) / area gone: no box (as facade_mail/_aprs_srv)
            return None

    def close(self):
        """ the window closes: the rounds on the way are cancelled """
        for rq in self._rounds.values():
            rq.close()

    def _core_sec_cfg(self):
        """ the core's security config as last answered (None before); asks again without waiting """
        now = time.monotonic()
        if self._sec_busy and now - self._sec_asked >= 2 * SEC_CFG_RENEW_S:
            self._sec_busy = False      # no answer ever came (client closed, job dropped): ask again (SECURITY-19)
        if self._owner is not None and not self._sec_busy and (not self._sec_asked or
                                                               now - self._sec_asked >= SEC_CFG_RENEW_S):
            from gui.guiMain.ui_access import core_query_then      # security.cfg is a slow query

            def answer(ok, _error, got):
                self._sec_busy = False
                if ok and isinstance(got, Mapping):
                    cfg = got.get('cfg')
                    self._sec_cfg = dict(cfg) if isinstance(cfg, Mapping) else None
            self._sec_asked = now
            try:
                job = core_query_then(self._owner, 'security.cfg', answer)
            except Exception as ex:     # noqa: BLE001 - a source never breaks the window
                _log_source_error(core_query_then, ex)
                job = 0
            self._sec_busy = job > 0            # -1: answered at once (done already ran), 0: refused
        return self._sec_cfg

    def __call__(self, sec_snap=None):
        for rq in self._rounds.values():
            rq.start()                  # A15: the first tick asks all three at once (no-op later)
        try:
            state = self._query('schema.state')
        except Exception as ex:     # noqa: BLE001 - refused (role) / core gone: the frame keeps its picture
            if not self._failed:
                self._failed = True
                _log_warning(f'System schema: schema.state: {ex}')
            return None
        self._failed = False
        if isinstance(state, Mapping) and not isinstance(state, dict):
            state = thaw(state)         # a query_async answer may come frozen; the state is filled in below
        elif isinstance(state, dict) and self._rounds:
            state = dict(state)         # the round keeps its answer: the next read must not see these keys
        if not isinstance(state, dict):
            return None
        if state.get('security') is None and isinstance(state.get('security_lines'), list):
            state['security'], state['security_state'] = (_safe(facade_security, state['security_lines'],
                                                                state.get('security_system')) or (None, None))
        if 'mail' not in state:
            state['mail'] = self._part('bbs.mailsrv_state', mail_of)
        if 'aprs_srv' not in state:
            state['aprs_srv'] = self._part('aprs.srv_status', aprs_srv_of)
        if state.get('security') is None and isinstance(sec_snap, dict):
            state['security'], state['security_state'] = (_safe(security_lines, sec_snap, self._core_sec_cfg())
                                                          or (None, None))
        return state


def facade_source(root_win):
    """ FacadeSource of the window's UiClient, None without one; root_win answers security.cfg too """
    get = getattr(root_win, 'get_ui_client', None)
    ui = get() if callable(get) else None
    return FacadeSource(ui, root_win) if ui is not None else None
