"""
Fern-GUI S2 (order 8): the message center over the core facade - DEV-BBS' names of bbs/bbs_ui_port_center.py
(BBS>KOORDINATION-235). Two adapters with the methods of the old facades, so the window keeps its code:
    PortRead    folders, list, read, rubrics, queue_partners, route_why, status (as BbsCenterRead) + own_call
    PortWriter  the methods of BbsCenterWrite the window uses (for write_model.can) and run(plan, on_done)
PortRead is called from the Tk thread (R55, KOORDINATION>GUI-174): DEV-BBS' reads are slow queries, each method
sends one with core_query_then (core_query_try) and gives done(answer, error) when its job_done.result came.
PortWriter.run is called from the Tk thread only: the commands go out one after the other with core_call_then,
each next one after the job_done of the one before.
Without DEV-BBS' module (has_query('bbs.msg_list') false) the window keeps the old facades in its helper thread.
Tk-free (the widget is anything with after / after_cancel).
"""
import sys
import time
from collections import deque

from gui.bbs_gui import bbs_async_snap
from gui.bbs_gui.bbs_async_snap import COMPOSE_CFG_KEPT
from gui.guiMain import ui_access
from gui.guiMain.ui_access import QUERY_BUSY, core_call_then, core_query, core_query_try

READ_ERRORS = (LookupError, ValueError, TypeError, RuntimeError, AttributeError)
OWN_CALL_S = 10.0               # the PMS own call is asked again after so long
READ_WAIT_MS = 30000           # a read whose job_done does not come gives (None, NO_ANSWER) after so long
NO_ANSWER = 'no answer from the core'
NO_BBS = ('BBS is off', 'not available')      # = bbs_ui_port_center OFF, NOT_AVAILABLE: 'no data' says it
RETRY_MS = 150                  # a read refused as busy (the client's open slow queries) goes again after so long
WRITE_WAIT_MS = 30000           # a write whose job_done does not come counts as failed after so long

# write_model step -> (command, argument names)
COMMANDS = {
    'set_flag': ('bbs.msg_flag', ('bid', 'mark', 'on')),
    'set_new': ('bbs.msg_set_new', ('bid', 'on')),
    'delete': ('bbs.msg_delete', ('folder', 'keys')),
    'restore': ('bbs.msg_restore', ('keys',)),
    'release': ('bbs.msg_release', ('bids',)),
    'hold': ('bbs.hold_by_hand', ('bids',)),        # BBS-295 (b)
    'dequeue': ('bbs.msg_dequeue', ('fwd_ids',)),
    'reroute': ('bbs.msg_reroute', ('fwd_id', 'partner')),
    'send_now': ('bbs.fwd_start', ('call',)),
}


def _widget_errors() -> tuple:
    """ what after / after_cancel of a gone window raises (tkinter.TclError, if Tk is loaded at all) """
    tk_mod = sys.modules.get('tkinter')
    return (RuntimeError, ValueError) + ((tk_mod.TclError,) if tk_mod is not None else ())


def plain_key(key):
    """ a mail key as the facade takes it: the trash key (mid, tag) as a list """
    return list(key) if isinstance(key, tuple) else key


def unpack_bytes(value):
    """ streams.pack bytes ({'__bytes__': hex}) back to bytes; times stay epoch numbers (data_model takes them) """
    if isinstance(value, dict):
        if set(value) == {'__bytes__'}:
            try:
                return bytes.fromhex(str(value['__bytes__']))
            except ValueError:
                return b''
        if set(value) == {'__time__'}:
            return value['__time__']
        return {k: unpack_bytes(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unpack_bytes(v) for v in value]
    return value


def _args(step: str, args: tuple) -> dict:
    name, keys = COMMANDS[step]
    out = dict(zip(keys, args))
    for k in ('keys', 'bids', 'fwd_ids'):
        if k in out:
            out[k] = [plain_key(v) for v in out[k] or []]
    if 'fwd_id' in out:
        out['fwd_id'] = str(out['fwd_id'])
    return out


class PortRead:
    """ BbsCenterRead's reads over the facade, from the Tk thread (R55, KOORDINATION>GUI-174): DEV-BBS' reads are
    slow queries (job_done.result), so each method takes done(answer, error) and returns at once. done comes once,
    in the Tk thread: (answer, None), or (None, error text) - refused, failed (the core's reason, e.g. 'BBS is
    off') or no answer within READ_WAIT_MS of the ask. After close() nothing comes any more (a closed window).
    One query at a time: the core lets a client have MAX_OPEN_QUERIES (2) slow queries open, shared by all
    windows of the process - the second stays for the others (the compose window's bbs.msg_save); refused as
    busy, the same query goes again after RETRY_MS. A query that is not slow (bbs.center_status) answers at once.
    R78 TB-FG-1 (the remote GUI on a slow link): where the answer of a query_async reaches the window (its
    collector polls the client) every read - the first one too - goes over core_query_async: the Tk thread never
    waits for the network, the window shows 'loading ...' until done; only stand-ins without it take the old way. """

    def __init__(self, owner, widget, clock=time.monotonic):
        self._owner = owner
        self._widget = widget           # after / after_cancel of the window (Tk thread)
        self._clock = clock
        self._own = (None, '')          # (when asked, call)
        self._own_out = 0               # PRIO 98 (R71): the ticket of the open compose_cfg ask, 0 = none
        self._open = {}                 # token -> after id of its time-out: asked, not answered
        self._queue = deque()           # (token, name, args, answered) not sent yet
        self._current = None            # token of the query on its way
        self._tickets = {}              # R78: token -> query_async ticket on its way
        self._retry_id = None
        self._in_next = False
        self._tree_out = False
        self._closed = False

    @property
    def busy(self) -> bool:
        """ a query is asked and not answered """
        return bool(self._open)

    def close(self):
        """ the window closes: no done any more, the timers go """
        self._closed = True
        for after_id in list(self._open.values()) + [self._retry_id]:
            self._cancel(after_id)
        self._open.clear()
        self._queue.clear()
        for ticket in self._tickets.values():
            ui_access.core_query_cancel(self._owner, ticket)
        self._tickets.clear()
        self._current = self._retry_id = None
        if self._own_out:
            ui_access.core_query_cancel(self._owner, self._own_out)
            self._own_out = 0

    def _cancel(self, after_id):
        if after_id is None:
            return
        try:
            self._widget.after_cancel(after_id)
        except _widget_errors():
            pass                        # the window is gone already

    def query_then(self, name, done, convert=None, **args):
        token = object()

        def finish(answer, error):
            if token not in self._open:
                return                  # answered already, timed out or closed
            self._cancel(self._open.pop(token))
            ticket = self._tickets.pop(token, 0)
            if ticket:                  # timed out while its query_async is out: no late done, its place free
                ui_access.core_query_cancel(self._owner, ticket)
            if self._current is token:
                self._current = None
            if not self._closed:
                if error is None and convert is not None:
                    answer = convert(answer)
                done(answer, error)
            self._next()

        def answered(ok, error, result):
            self._tickets.pop(token, None)
            if not ok:
                finish(None, str(error or '') or NO_ANSWER)
                return
            try:
                answer = unpack_bytes(result)
            except READ_ERRORS as ex:   # fail closed as the old facade: this part is 'no data'
                finish(None, f'{type(ex).__name__}: {ex}')
                return
            finish(answer, None)

        if self._closed:
            return
        self._open[token] = None
        self._queue.append((token, name, args, answered, finish))
        try:
            self._open[token] = self._widget.after(READ_WAIT_MS, lambda: finish(None, NO_ANSWER))
        except _widget_errors():
            finish(None, NO_ANSWER)     # the window went in between
            return
        self._next()

    def _retry(self):
        self._retry_id = None
        self._next()

    def _next(self):
        """ sends the next query when none is on its way """
        if self._in_next:
            return                      # a done of the loop below: the loop goes on itself
        self._in_next = True
        try:
            while not self._closed and self._current is None and self._retry_id is None and self._queue:
                entry = self._queue.popleft()
                token, name, args, answered, finish = entry
                if token not in self._open:
                    continue            # timed out while waiting
                self._current = token
                if bbs_async_snap._async_ok(self._owner):
                    # R78 TB-FG-1: never wait in the Tk thread; 0 = not sent (no fall-back the old way, R69)
                    ticket = int(ui_access.core_query_async(self._owner, name, answered, **args) or 0)
                    if ticket > 0:
                        if token in self._open:
                            self._tickets[token] = ticket
                            break
                        continue        # its done came already (finish ran)
                    finish(None, NO_ANSWER)
                    continue
                try:
                    job, reason = core_query_try(self._owner, name, answered, **args)
                except READ_ERRORS as ex:
                    job, reason = 0, f'{type(ex).__name__}: {ex}'
                if job > 0:
                    break               # its job_done comes later
                if job < 0:
                    continue            # answered at once (finish ran)
                if reason.endswith(QUERY_BUSY):
                    self._current = None
                    self._queue.appendleft(entry)
                    try:
                        self._retry_id = self._widget.after(RETRY_MS, self._retry)
                    except _widget_errors():
                        finish(None, NO_ANSWER)
                    break
                finish(None, reason or NO_ANSWER)   # refused or no connection (logged by ui_access)
        finally:
            self._in_next = False

    def folders(self, done):
        def convert(rows):
            if not isinstance(rows, list):
                return None
            # DEV-BBS' handler gives BbsCenterRead's rows {id, parent, count, new}; its module text says
            # {folder, new, total} - both are taken
            return [{'id': r.get('id', r.get('folder')), 'count': r.get('count', r.get('total')), 'new': r.get('new')}
                    for r in rows if isinstance(r, dict)]
        self.query_then('bbs.folders', done, convert)

    def list(self, done, folder, before_id=None, limit=50, rubric=None, partner=None, query=None):
        # query is the search of the window as the old facade took it: {subject, from, to} or {text, fields}
        # (data_model.search_query)
        self.query_then('bbs.msg_list', done, folder=str(folder), before_id=int(before_id or 0), limit=int(limit),
                  rubric=str(rubric or ''), partner=str(partner or ''),
                  query=dict(query) if isinstance(query, dict) else {})

    def read(self, done, folder, key):
        self.query_then('bbs.msg_read', done, folder=str(folder), key=plain_key(key))

    def rubrics(self, done):
        self.query_then('bbs.rubrics', done)

    def queue_partners(self, done):
        self.query_then('bbs.queue_partners', done)

    def route_why(self, done, bid, partner=''):
        self.query_then('bbs.route_why', done, bid=str(bid or ''), partner=str(partner or ''))

    def status(self, done):
        self.query_then('bbs.center_status', done)

    def tree(self, done):
        """ what the tree needs, asked side by side: done({folders, rubrics, partners, status}, error) once all
        came; error is the folders' (no folders: no data), a missing other part is None as before """
        parts = {'folders': self.folders, 'rubrics': self.rubrics, 'partners': self.queue_partners,
                 'status': self.status}
        got, errors = {}, {}

        def one(key):
            def came(answer, error):
                got[key] = answer
                if error is not None:
                    errors[key] = error
                if len(got) == len(parts):
                    self._tree_out = False
                    done(got, errors.get('folders'))
            return came

        if self._tree_out:
            return                      # the last one is still on its way (the 5 s refresh)
        self._tree_out = True
        for key, ask in parts.items():
            ask(one(key))

    def own_call(self) -> str:
        """ the PMS own call (bbs.compose_cfg user, a plain query), asked again after OWN_CALL_S. PRIO 98 (R71):
            with a polling collector over query_async - the last call meanwhile, at first the one of the compose
            cfg kept on the main window (COMPOSE_CFG_KEPT); a stand-in without one asks at once as before """
        asked, call = self._own
        now = self._clock()
        if asked is None:
            call = _call_of(getattr(self._owner, COMPOSE_CFG_KEPT, None))
        if (asked is None or now - asked >= OWN_CALL_S) and not self._own_out:
            self._own = (now, call)
            if bbs_async_snap._async_ok(self._owner):
                self._own_out = int(ui_access.core_query_async(self._owner, 'bbs.compose_cfg', self._own_came) or 0)
                if self._own_out:
                    return call
            try:
                cfg = unpack_bytes(core_query(self._owner, 'bbs.compose_cfg'))
            except READ_ERRORS:
                cfg = None
            call = _call_of(cfg)
            self._own = (now, call)
        return self._own[1]

    def _own_came(self, ok, _error, value=None):
        self._own_out = 0
        if self._closed or not ok:
            return
        try:
            cfg = unpack_bytes(value)
        except READ_ERRORS:
            return
        self._own = (self._own[0], _call_of(cfg))


def _call_of(cfg) -> str:
    return str(cfg.get('user', '') or '') if isinstance(cfg, dict) else ''


class PortWriter:
    """ the write side over the facade. The step methods exist so write_model.can() sees what the facade does
    (hold: BBS-295 b, bbs.hold_by_hand); the window runs a plan with run(), never the methods """

    def __init__(self, owner, after):
        self._owner = owner
        self._after = after             # after(ms, fnc) -> id of the Tk thread (the window's after)
        self._timers = set()            # TW-158: the time-outs of running steps, cancelled by close()
        self._closed = False
        self._cancel = getattr(getattr(after, '__self__', None), 'after_cancel', None)

    def close(self):
        """ TW-158: the window closes - the time-outs go (they would call a command of the gone window) and no
        on_done follows """
        self._closed = True
        for after_id in list(self._timers):
            if self._cancel is not None:
                try:
                    self._cancel(after_id)
                except _widget_errors():
                    pass
        self._timers.clear()

    def _step(self, *_args):
        raise RuntimeError('PortWriter: run(plan, on_done) only')

    set_flag = set_new = delete = restore = release = hold = dequeue = reroute = send_now = _step

    def run(self, plan, on_done):
        """ Tk thread: the steps one after the other; on_done((all ok, first error text), None) once, like
        write_model.run_plan in the helper thread. A refused step or one without job_done counts as failed. """
        steps = list(plan or [])
        state = {'ok': True, 'err': '', 'over': False}

        def finish():
            if not state['over']:
                state['over'] = True
                if not self._closed:
                    on_done((state['ok'], state['err']), None)

        def failed(err):
            state['ok'] = False
            state['err'] = state['err'] or str(err or '')

        def next_step():
            if state['over'] or self._closed:
                state['over'] = True
                return
            if not steps:
                finish()
                return
            step, args = steps.pop(0)
            if step not in COMMANDS:
                failed('')
                next_step()
                return
            name = COMMANDS[step][0]
            token = object()
            state['token'] = token

            def done(ok, error):
                if state['over'] or state.get('token') is not token:
                    return              # came after its time-out: that step was counted already
                state['token'] = None
                if not ok:
                    failed(error)
                next_step()

            def late():
                self._timers.discard(state.get('timer'))
                if state.get('token') is token:
                    state['token'] = None
                    failed('')
                    next_step()

            if not core_call_then(self._owner, name, done, **_args(step, args)):
                state['token'] = None
                failed('')
                next_step()
                return
            state['timer'] = self._after(WRITE_WAIT_MS, late)
            self._timers.add(state['timer'])

        next_step()
