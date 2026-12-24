"""
Fern-GUI S2 (order 8): the message center over the core facade - DEV-BBS' names of bbs/bbs_ui_port_center.py
(BBS>KOORDINATION-235). Two adapters with the methods of the old facades, so the window keeps its code:
    PortRead    folders, list, read, rubrics, queue_partners, route_why, status (as BbsCenterRead) + own_call
    PortWriter  the methods of BbsCenterWrite the window uses (for write_model.can) and run(plan, on_done)
PortRead is called from the window's helper thread (a query waits for its answer there; DEV-Core's slow path with
job_done.result takes over inside _ask later). PortWriter.run is called from the Tk thread only: the commands go
out one after the other with core_call_then, each next one after the job_done of the one before.
Until R54 brings the module in, the window keeps the old facades (has_query('bbs.msg_list')). Tk-free.
"""
import time

from gui.guiMain.ui_access import core_call_then, core_query

READ_ERRORS = (LookupError, ValueError, TypeError, RuntimeError, AttributeError)
OWN_CALL_S = 10.0               # the PMS own call is asked again after so long
WRITE_WAIT_MS = 30000           # a write whose job_done does not come counts as failed after so long

# write_model step -> (command, argument names)
COMMANDS = {
    'set_flag': ('bbs.msg_flag', ('bid', 'mark', 'on')),
    'set_new': ('bbs.msg_set_new', ('bid', 'on')),
    'delete': ('bbs.msg_delete', ('folder', 'keys')),
    'restore': ('bbs.msg_restore', ('keys',)),
    'release': ('bbs.msg_release', ('bids',)),
    'dequeue': ('bbs.msg_dequeue', ('fwd_ids',)),
    'reroute': ('bbs.msg_reroute', ('fwd_id', 'partner')),
    'send_now': ('bbs.fwd_start', ('call',)),
}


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
    """ BbsCenterRead's methods over the facade; None where the old facade said 'not available' """

    def __init__(self, owner, clock=time.monotonic):
        self._owner = owner
        self._clock = clock
        self._own = (None, '')          # (when asked, call)

    def _ask(self, name, **args):
        try:
            return unpack_bytes(core_query(self._owner, name, **args))
        except READ_ERRORS:
            return None                 # fail closed as the old facade: this part is 'no data'

    def folders(self):
        rows = self._ask('bbs.folders')
        if rows is None:
            return None
        return [{'id': r.get('folder'), 'count': r.get('total'), 'new': r.get('new')}
                for r in rows if isinstance(r, dict)]

    def list(self, folder, before_id=None, limit=50, rubric=None, partner=None, query=None):
        # query is the search of the window as the old facade took it: {subject, from, to} or {text, fields}
        # (data_model.search_query) - DEV-BBS' list says str (BBS>KOORDINATION-235), asked to take the dict
        return self._ask('bbs.msg_list', folder=str(folder), before_id=int(before_id or 0), limit=int(limit),
                         rubric=str(rubric or ''), partner=str(partner or ''),
                         query=dict(query) if isinstance(query, dict) else {})

    def read(self, folder, key):
        return self._ask('bbs.msg_read', folder=str(folder), key=plain_key(key))

    def rubrics(self):
        return self._ask('bbs.rubrics')

    def queue_partners(self):
        return self._ask('bbs.queue_partners')

    def route_why(self, bid, partner=''):
        return self._ask('bbs.route_why', bid=str(bid or ''), partner=str(partner or ''))

    def status(self):
        return self._ask('bbs.center_status')

    def own_call(self) -> str:
        """ the PMS own call (bbs.compose_cfg user), asked again after OWN_CALL_S """
        asked, call = self._own
        now = self._clock()
        if asked is None or now - asked >= OWN_CALL_S:
            cfg = self._ask('bbs.compose_cfg')
            call = str((cfg or {}).get('user', '') or '') if isinstance(cfg, dict) else ''
            self._own = (now, call)
        return call


class PortWriter:
    """ the write side over the facade. The step methods exist so write_model.can() sees what the facade does
    (hold is not there: that button stays grey); the window runs a plan with run(), never the methods """

    def __init__(self, owner, after):
        self._owner = owner
        self._after = after             # after(ms, fnc) -> id of the Tk thread (the window's after)

    def _step(self, *_args):
        raise RuntimeError('PortWriter: run(plan, on_done) only')

    set_flag = set_new = delete = restore = release = dequeue = reroute = send_now = _step

    def run(self, plan, on_done):
        """ Tk thread: the steps one after the other; on_done((all ok, first error text), None) once, like
        write_model.run_plan in the helper thread. A refused step or one without job_done counts as failed. """
        steps = list(plan or [])
        state = {'ok': True, 'err': '', 'over': False}

        def finish():
            if not state['over']:
                state['over'] = True
                on_done((state['ok'], state['err']), None)

        def failed(err):
            state['ok'] = False
            state['err'] = state['err'] or str(err or '')

        def next_step():
            if state['over']:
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
                if state.get('token') is token:
                    state['token'] = None
                    failed('')
                    next_step()

            if not core_call_then(self._owner, name, done, **_args(step, args)):
                state['token'] = None
                failed('')
                next_step()
                return
            self._after(WRITE_WAIT_MS, late)

        next_step()
