"""
KOORDINATION>BBS-116: how the BBS settings window and its dialogs reach the BBS - only through the S2 facade
(bbs/bbs_ui_port_settings.py, userdb.*, mh.*), never through the live BBS object.

    link = BbsLink(root_win)
    req = link.query_then('bbs.suggestions')        # Tk thread; the dialogs poll it with after()
    req.poll()                                   # None while it runs, ('ok', result) or ('err', text)
    link.send('bbs.fwdneg_drop', call='MD2BBS')  # without waiting; a failure is logged
    link.partner_states()                        # {call: {...}}, {} without an answer (memory, short query)
                                                 # S3.4b point 4: kept until bbs_changed (or MAX_AGE_S), renewed
                                                 # over query_async (gui/guiMain/ui_query_cache)
    link.has_bbs_pw('MD2BBS')                    # True / False, None without an answer
    link.axip_lookup()                           # {'userdb': .get_AXIP(call), 'mh': .get_mh_db_by_port(port_id)}

A slow query or a command answers in its job_done (Tk thread); a short query at once. Tk-free.
"""
from types import SimpleNamespace

from cfg.logger_config import logger
from gui.guiMain import ui_access
from gui.guiMain.ui_query_cache import QueryCache

NO_CORE = 'no connection to the core'
BBS_OFF = 'BBS is off'          # = bbs_ui_port_settings.OFF: the reason of a request while the BBS is off
SLOW_HERE = 'slow query: ask it with query_then'      # request() of a slow query (KOORDINATION>BBS-124)


class Request:
    """ the answer of one question to the core: poll() -> None while it runs, else ('ok', result) | ('err', text) """
    def __init__(self):
        self._slot = None

    def finish(self, ok: bool, error: str = '', result=None):
        if self._slot is None:
            self._slot = ('ok', result) if ok else ('err', str(error or NO_CORE))

    def poll(self):
        return self._slot


def _collector(owner):
    for obj in (owner, getattr(owner, '_gui_root', None), getattr(owner, '_root_class', None),
                getattr(owner, '_root_cl', None), getattr(owner, '_gui', None), getattr(owner, '_root_win', None)):
        col = getattr(obj, 'ui_collector', None) if obj is not None else None
        if col is not None:
            return col
    return None


class BbsLink:
    KEPT = ('bbs.partner_states',)      # S3.4b point 4: read on every refresh of two tabs (REFRESH_MS 2 s each)
    # live state (connecting, waiting for its window ...) that the forward loop changes without bbs_changed: kept
    # shorter than the tabs' refresh, so each refresh renews it over query_async without waiting and shows it one
    # refresh later at most; both tabs share one query. bbs_changed renews it at once
    PARTNER_MAX_AGE_S = 1.5

    def __init__(self, owner):
        """ owner: the main window (or what ui_access finds its UiClient through) """
        self._owner = owner
        self._kept = QueryCache(lambda name, default, **args: self._ask_now(name, **args),
                                lambda name, args, done: ui_access.core_query_async(self._owner, name, done, **args),
                                lambda ticket: ui_access.core_query_cancel(self._owner, ticket),
                                max_age_s=self.PARTNER_MAX_AGE_S)

    def on_bbs_changed(self, what: str = ''):
        """ event bbs_changed: the kept answers are renewed now """
        for name in self.KEPT:
            self._kept.invalidate(name)

    def close(self):
        """ the settings window closes: nothing kept, its renewals on the way cancelled (the owner is the main
        window: its other queries stay) """
        self._kept.close()

    # ---------------------------------------------------------------- the two ways to the core (tests replace them)
    def _ask_now(self, name: str, **args):
        """ a short query: its answer, None if refused or not answered """
        return ui_access.core_query(self._owner, name, **args)

    def _ask(self, name: str, req: Request, **args):
        """ a slow query or a command: req is finished by its job_done """
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        if name in QUERIES:
            if not getattr(QUERIES[name], 'slow', False):
                answer = self._ask_now(name, **args)
                req.finish(answer is not None, '' if answer is not None else NO_CORE, answer)
                return
            job, why = ui_access.core_query_try(self._owner, name, req.finish, **args)
            if not job:
                req.finish(False, why)
            return
        cmd = COMMANDS.get(name)
        if cmd is not None and cmd.result:
            self._call_result(name, req, **args)
            return
        if not ui_access.core_call_then(self._owner, name, lambda ok, error: req.finish(ok, error), **args):
            req.finish(False, NO_CORE)

    def _call_result(self, name: str, req: Request, **args):
        """ a command with a result (KOORDINATION>CORE-96): the result comes in its job_done, only to this client -
            the collector's result subscription takes it (as for the slow queries) """
        client, col = ui_access.client_of(self._owner), _collector(self._owner)
        if client is None or col is None or not hasattr(col, 'result_waiters') or not col.results_of(client):
            req.finish(False, NO_CORE)
            return
        job = ui_access.core_call(self._owner, name, **args)
        if not job:
            req.finish(False, NO_CORE)
            return
        waiters = col.result_waiters
        while len(waiters) >= ui_access.JOB_WAITERS_MAX:
            waiters.pop(next(iter(waiters)))
        waiters[job] = req.finish

    # ---------------------------------------------------------------- for the window
    def request(self, name: str, **args) -> Request:
        """ a command or a short query. A slow query is refused here: it goes through query_then, the one
            asynchronous way the GUI check knows (tests/test_gui_slow_query_async, KOORDINATION>BBS-124) """
        req = Request()
        from core.ui_port.queries import QUERIES
        if name in QUERIES and getattr(QUERIES[name], 'slow', False):
            req.finish(False, SLOW_HERE)
            return req
        self._ask(name, req, **args)
        return req

    def query_then(self, name: str, **args) -> Request:
        """ a query, slow ones asynchronously (core_query_try, job_done.result): the Request ends with its answer """
        req = Request()
        self._ask(name, req, **args)
        return req

    def send(self, name: str, **args):
        """ a command without waiting for it in the window; a failure goes to the log """
        def done(ok, error='', _result=None):
            if not ok:
                logger.warning(f"BBS settings: {name} failed: {error or NO_CORE}")
        req = Request()
        req.finish = lambda ok, error='', result=None: done(ok, error, result)
        self._ask(name, req, **args)

    def partner_states(self) -> dict:
        got = self._kept.get('bbs.partner_states')
        return got if isinstance(got, dict) else {}

    def has_bbs_pw(self, call: str):
        """ the user DB holds a BBS password for call (yes/no only, never the password); None without an answer """
        got = self._ask_now('userdb.bbs_pw_set', calls=[str(call)])
        if not isinstance(got, dict) or not got:
            return None
        return bool(next(iter(got.values())))

    def pw_check(self):
        """ has_bbs_pw for the partner tab and bbs_cfg_check: call -> bool; None if the core does not answer now (then
            nothing is checked, as before without a user DB). A later missing answer counts as 'present' (no false
            warning) """
        if not isinstance(self._ask_now('userdb.bbs_pw_set', calls=[]), dict):
            return None

        def check(call: str) -> bool:
            got = self.has_bbs_pw(call)
            return True if got is None else got
        return check

    def axip_lookup(self) -> dict:
        """ the AXIP suggestion of the partner tab (partner_model.axip_suggestion) reads these two """
        return {'userdb': _UserDbAxip(self), 'mh': _MhAxip(self)}


class _UserDbAxip:
    def __init__(self, link):
        self._link = link

    def get_AXIP(self, call: str):
        got = self._link._ask_now('userdb.axip', call=str(call))
        if not isinstance(got, dict) or not got.get('host'):
            return None
        return str(got['host']), int(got.get('port') or 0)


class _MhAxip:
    """ mh.axip rows as the MH entries axip_suggestion reads (own_call, route, axip_add, last_seen): direct (heard
        without digipeaters) and last_seen (epoch or None) of DEV-Statistik """
    def __init__(self, link):
        self._link = link

    def get_mh_db_by_port(self, port_id) -> dict:
        got = self._link._ask_now('mh.axip', port_id=int(port_id))
        out = {}
        for n, row in enumerate(got if isinstance(got, list) else ()):
            if not isinstance(row, dict):
                continue
            addr = row.get('addr') or ['', 0]
            out[n] = SimpleNamespace(own_call=str(row.get('call') or ''),
                                     route=[] if row.get('direct') else ['?'],
                                     axip_add=(str(addr[0]), int(addr[1] or 0)) if len(addr) > 1 else ('', 0),
                                     last_seen=float(row.get('last_seen') or 0))
        return out


class OffLink(BbsLink):
    """ a window built without the settings window (tests, a tab alone): every request ends with BBS_OFF """
    def __init__(self):
        BbsLink.__init__(self, None)

    def _ask_now(self, name: str, **args):
        return None

    def _ask(self, name: str, req: Request, **args):
        req.finish(False, BBS_OFF)

    def axip_lookup(self) -> dict:
        return {}


def link_of(root_win) -> BbsLink:
    """ the BbsLink of the settings window (get_bbs_link), an OffLink without one """
    get = getattr(root_win, 'get_bbs_link', None)
    link = get() if callable(get) else None
    return link if isinstance(link, BbsLink) else OffLink()


POLL_MS = 100


def when_done(widget, req: Request, on_done, poll_ms: int = POLL_MS):
    """ Tk thread: on_done(('ok', result) | ('err', text)) once req is answered - at once if it is already, else
        polled with widget.after(); nothing if the widget is gone first """
    res = req.poll()
    if res is not None:
        on_done(res)
        return
    try:
        widget.after(poll_ms, lambda: _again(widget, req, on_done, poll_ms))
    except Exception:           # TclError: the window is closed, the answer is not wanted any more
        return


def _again(widget, req, on_done, poll_ms):
    try:
        if not widget.winfo_exists():
            return
    except Exception:           # TclError: destroyed
        return
    when_done(widget, req, on_done, poll_ms)
