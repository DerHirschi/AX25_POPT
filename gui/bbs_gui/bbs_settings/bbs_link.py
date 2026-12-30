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
    link.has_bbs_pw('MD2BBS')                    # True / False, None without an answer (yet)
    link.axip_lookup()                           # {'userdb': .get_AXIP(call), 'mh': .get_mh_db_by_port(port_id)}
    link.on_ready = fn                           # PRIO 98 (DEV-GUI-2): fn(what), what 'pw' / 'axip' / 'partner',
                                                 # Tk thread, when a first answer came or a renewal changed one
PRIO 98 R71: partner_states, pw_check / has_bbs_pw and axip_lookup never wait with query_async - their first read
primes the kept entry (QueryCache.prime) and gives "no answer yet" (None / {}); on_ready says when it came. Without
query_async (no client, a collector without poll_client) they ask at once as before.

A slow query or a command answers in its job_done (Tk thread). A short query through request / query_then goes over
query_async (Wartestelle #8, R68: the window no longer waits a round for each of them while it opens), at once
the old way without it. Tk-free.
"""
import time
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
    from gui.guiMain.ui_access import owner_roots
    for obj in owner_roots(owner):          # the one list of ui_access (R67)
        col = getattr(obj, 'ui_collector', None) if obj is not None else None
        if col is not None:
            return col
    return None


def _args_refused(name: str, args: dict) -> str:
    """ the reason the core's argument check (Command.check_args: plain, known, typed) gives, '' when it passes or
        the command is not known here - the GUI shows the real reason instead of 'no connection to the core' """
    from core.ui_port.commands import COMMANDS, CommandRefused
    cmd = COMMANDS.get(name)
    if cmd is None:
        return ''
    try:
        cmd.check_args(args)
    except CommandRefused as ex:
        return str(ex) or NO_CORE
    except Exception:       # noqa: BLE001 - a check that fails here is left to the core, which answers itself
        return ''
    return ''


def async_ok(owner) -> bool:
    """ #8: a query_async answer reaches owner - its collector polls the client (TkUiCollector.drain) """
    return owner is not None and hasattr(_collector(owner), 'poll_client')


_KEPT_ATTR = '_bbs_link_kept'       # on the main window: (client, QueryCache) - shared by the settings windows
PW_PROBE = 'userdb.bbs_pw_set'      # pw_check: does the core answer at all (calls=[] -> {})
READY_WHAT = {'userdb.bbs_pw_set': 'pw', 'userdb.axip': 'axip', 'mh.axip': 'axip', 'bbs.partner_states': 'partner'}


class BbsLink:
    KEPT = ('bbs.partner_states',)      # S3.4b point 4: read on every refresh of two tabs (REFRESH_MS 2 s each)
    # live state (connecting, waiting for its window ...) that the forward loop changes without bbs_changed: kept
    # shorter than the tabs' refresh, so each refresh renews it over query_async without waiting and shows it one
    # refresh later at most; both tabs share one query. bbs_changed renews it at once
    PARTNER_MAX_AGE_S = 1.5

    def __init__(self, owner):
        """ owner: the main window (or what ui_access finds its UiClient through) """
        self._owner = owner
        self._own_kept = None           # without a main window that takes it: this link's own cache
        self._shared = False
        self._on_ready = None           # fn(what): see the module text
        self._closed = False
        self._listening = None          # the cache this link listens to
        self._open = []                 # BBS-271: the Requests of request() / query_then() not answered yet

    @property
    def on_ready(self):
        return self._on_ready

    @on_ready.setter
    def on_ready(self, fnc):
        """ set: the link listens to the kept answers from now on (also before its first read) """
        self._on_ready = fnc
        if fnc is not None and not self._closed:
            _ = self._kept

    @property
    def _kept(self) -> QueryCache:
        cache = self._kept_cache()
        if self._listening is not cache and not self._closed:
            listeners = getattr(cache, 'bbs_listeners', None)
            if listeners is not None:
                listeners.append(self)
            self._listening = cache
        return cache

    def _kept_cache(self) -> QueryCache:
        """ Wartestelle #8 (R68, pattern of gui/settings/core_link): the kept answers live on the main window for
        its client, so a settings window opened again shows them at once (renewed over query_async) instead of
        waiting a round; a new client starts empty. Without a client / owner: per link as before """
        client = ui_access.client_of(self._owner) if self._owner is not None else None
        if client is not None:
            got = getattr(self._owner, _KEPT_ATTR, None)
            if got is not None and got[0] is client:
                self._shared = True
                return got[1]
            if got is not None:
                got[1].close()          # another client: nothing of the old one is shown
            cache = self._new_cache()
            try:
                setattr(self._owner, _KEPT_ATTR, (client, cache))
                self._shared = True
                return cache
            except AttributeError:      # an owner without attributes (slots): per link
                pass
        if self._own_kept is None:
            self._own_kept = self._new_cache()
        return self._own_kept

    def _new_cache(self) -> QueryCache:
        owner = self._owner
        cache = None

        def ask_async(name, args, done):
            def answered(ok, error='', value=None):
                done(ok, error, value)
                if cache is not None:
                    _tell(cache, name, args, ok, value)
            return ui_access.core_query_async(owner, name, answered, **args)
        cache = QueryCache(lambda name, default, **args: self._ask_now(name, **args), ask_async,
                           lambda ticket: ui_access.core_query_cancel(owner, ticket),
                           max_age_s=self.PARTNER_MAX_AGE_S)
        cache.bbs_listeners = []        # the links of the settings windows that read it (on_ready)
        cache.bbs_seen = {}             # (name, args) -> the last answer told
        return cache

    def _kept_value(self, name: str, default=None, **args):
        """ PRIO 98: the kept answer; the first read primes it over query_async and gives default at once (the
        answer: on_ready). Without query_async: asked at once (waits), as before """
        kept = self._kept
        if not kept.has(name, **args) and kept.prime(name, default, **args):
            return default
        return kept.get(name, default, **args)

    def _ready(self, what: str):
        fnc = self._on_ready
        if fnc is None or self._closed:
            return
        try:
            fnc(what)
        except Exception as ex:     # noqa: BLE001 - one window's redraw never stops the others
            logger.warning(f'BBS settings: on_ready({what}) failed: {ex!r}')

    def on_bbs_changed(self, what: str = ''):
        """ event bbs_changed: the kept answers are renewed now """
        for name in self.KEPT:
            self._kept.invalidate(name)

    def close(self):
        """ the settings window closes. Its own cache: nothing kept, its renewals on the way cancelled. The main
        window's: kept for the next window (a late renewal only lands there; MAX_AGE renews a missed bbs_changed) """
        self._closed = True
        self._on_ready = None
        listeners = getattr(self._listening, 'bbs_listeners', None)
        if listeners is not None and self in listeners:
            listeners.remove(self)
        self._listening = None
        if self._own_kept is not None:
            self._own_kept.close()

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
                if self._ask_async(name, req, **args):
                    return              # Wartestelle #8: its done finishes req in a later collector round
                answer = self._ask_now(name, **args)
                req.finish(answer is not None, '' if answer is not None else NO_CORE, answer)
                return
            job, why = ui_access.core_query_try(self._owner, name, req.finish, **args)
            if not job:
                req.finish(False, why)
            return
        cmd = COMMANDS.get(name)
        if cmd is None:
            way = self._remote_way(name)
            if way == 'query':
                # GUI-2>KOORDINATION-275: the remote GUI has not the area modules (S2) - a bbs.* query of its login
                # goes over core_query_try (query_async there: value or job, req gets the value)
                job, why = ui_access.core_query_try(self._owner, name, req.finish, **args)
                if not job:
                    req.finish(False, why or NO_CORE)
                return
            if way == 'command':
                self._call_result(name, req, **args)     # job_done.result (None for a command without one)
                return
        if cmd is not None and cmd.result:
            self._call_result(name, req, **args)
            return
        job, why = ui_access.core_call_then_try(self._owner, name, lambda ok, error: req.finish(ok, error), **args)
        if not job:
            req.finish(False, why or NO_CORE)       # R71: the core's refusal, not always 'no connection' (live log)

    def _ask_async(self, name: str, req: Request, **args) -> bool:
        """ a short query without waiting (query_async): True if sent, req is finished by its done; False without
        a client / query_async or without a collector to deliver the done (it polls the client) - then it is asked
        at once """
        def done(ok, error='', value=None):
            req.finish(bool(ok) and value is not None, error or ('' if ok else NO_CORE), value)
        if not async_ok(self._owner):
            return False
        return bool(ui_access.core_query_async(self._owner, name, done, **args))

    def _call_result(self, name: str, req: Request, **args):
        """ a command with a result (KOORDINATION>CORE-96): the result comes in its job_done, only to this client -
            the collector's result subscription takes it (as for the slow queries) """
        refused = _args_refused(name, args)
        if refused:                     # the core would refuse it as well: its reason, not 'no connection' (live log)
            req.finish(False, refused)
            return
        client, col = ui_access.client_of(self._owner), _collector(self._owner)
        if client is None or col is None or not hasattr(col, 'result_waiters') or not col.results_of(client):
            req.finish(False, NO_CORE)
            return
        job, why = ui_access.core_call_try(self._owner, name, **args)
        if not job:
            req.finish(False, why or NO_CORE)
            return
        waiters = col.result_waiters
        while len(waiters) >= ui_access.JOB_WAITERS_MAX:
            waiters.pop(next(iter(waiters)))
        waiters[job] = req.finish

    def _remote_way(self, name: str) -> str:
        """ a name this process does not know (the remote GUI loads no area module): 'query' / 'command' as the
        login of the client offers it (NetClient.query_names / command_names), '' if it offers neither """
        client = ui_access.client_of(self._owner)
        for way, attr in (('query', 'query_names'), ('command', 'command_names')):
            names = getattr(client, attr, None)
            if isinstance(names, frozenset) and name in names:
                return way
        return ''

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
        return self._track(req)

    def query_then(self, name: str, **args) -> Request:
        """ a query, slow ones asynchronously (core_query_try, job_done.result): the Request ends with its answer """
        req = Request()
        self._ask(name, req, **args)
        return self._track(req)

    OPEN_MAX_S = 30.0                   # BBS-271: a Request not finished after this long no longer counts as out

    def _track(self, req: Request) -> Request:
        if req.poll() is None:
            self._open.append((time.monotonic(), req))
        return req

    def waiting(self) -> bool:
        """ KOORDINATION>BBS-271 (PRIO 176, pattern of PRP-136): a question of the window is out - its answer or its
            deadline (both finish the Request) ends it. The kept partner states are not counted: they are renewed
            every refresh and show the last answer meanwhile """
        now = time.monotonic()
        self._open = [(t, req) for t, req in self._open if req.poll() is None and now - t <= self.OPEN_MAX_S]
        return bool(self._open) and not self._closed

    def send(self, name: str, **args):
        """ a command without waiting for it in the window; a failure goes to the log """
        def done(ok, error='', _result=None):
            if not ok:
                logger.warning(f"BBS settings: {name} failed: {error or NO_CORE}")
        req = Request()
        req.finish = lambda ok, error='', result=None: done(ok, error, result)
        self._ask(name, req, **args)

    def partner_states(self) -> dict:
        got = self._kept_value('bbs.partner_states')
        return got if isinstance(got, dict) else {}

    def has_bbs_pw(self, call: str):
        """ the user DB holds a BBS password for call (yes/no only, never the password); None without an answer -
            with query_async also while the first one is on its way (then on_ready('pw')) """
        got = self._kept_value('userdb.bbs_pw_set', None, calls=[str(call)])
        if not isinstance(got, dict) or not got:
            return None
        return bool(next(iter(got.values())))

    def pw_check(self):
        """ has_bbs_pw for the partner tab and bbs_cfg_check: call -> bool; None if the core does not answer (yet:
            on_ready('pw') follows; then nothing is checked, as before without a user DB). A missing answer for a
            call counts as 'present' (no false warning) until it is there (on_ready('pw')) """
        if not isinstance(self._kept_value(PW_PROBE, None, calls=[]), dict):   # #8: kept, no round on every open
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
        got = self._link._kept_value('userdb.axip', None, call=str(call))     # None at first: on_ready('axip')
        if not isinstance(got, dict) or not got.get('host'):
            return None
        return str(got['host']), int(got.get('port') or 0)


class _MhAxip:
    """ mh.axip rows as the MH entries axip_suggestion reads (own_call, route, axip_add, last_seen): direct (heard
        without digipeaters) and last_seen (epoch or None) of DEV-Statistik """
    def __init__(self, link):
        self._link = link

    def get_mh_db_by_port(self, port_id) -> dict:
        got = self._link._kept_value('mh.axip', None, port_id=int(port_id))   # None at first: on_ready('axip')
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


def _tell(cache, name: str, args: dict, ok: bool, value):
    """ an answer the cache took: the listening links hear what changed (the first answer, then a new value) """
    what = READY_WHAT.get(name)
    if what is None or not ok or value is None or not cache.has(name, **args):
        return
    from gui.guiMain.ui_query_cache import args_key
    key = (name, args_key(args))
    if key in cache.bbs_seen and cache.bbs_seen[key] == value:
        return
    cache.bbs_seen[key] = value
    for link in list(cache.bbs_listeners):
        link._ready(what)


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
