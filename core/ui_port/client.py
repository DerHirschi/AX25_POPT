"""
S2 (Fern-GUI, §3.1): UiClient - the only object a user interface knows of the core.

    client = LocalClient(core)                              # same process (S2); NetClient over the network (S4)
    client.client_id                                        # issued by the core ('local1'), never chosen (M2)
    rows = client.query('channels')                         # snapshot: frozen, read without a lock
    row = client.query('channel', ch_id=3)                  # short job: waits at most 0.5 s
    job_id = client.call('chan.set_rnr', ch_id=3, on=True)  # command: queued, result as job_done (tag=client_id)
    sub = client.subscribe(handler, kinds={'channel_changed', 'job_done'})
    t = client.query_async('channel', {'ch_id': 3}, done, owner='win7')   # S3.4c: never waits; 0 = refused
    client.poll()                                           # the GUI's tick: done(ok, error, value) in this thread
    client.cancel(t); client.cancel_owner('win7')           # no done after that
    client.close()                                          # subscriptions and the id go away

name is positional only: a command or query may have an argument called 'name' (alarm.reset).
Errors: CommandRefused / QueryRefused (not allowed, unknown, wrong arguments, limits), QueryTimeout (core busy),
JobFailed (a query failed; for 'net' with a general text). A command never runs in the caller's thread and never
returns a live object; neither does a query (copies of plain data).

Origins are class constants (security review M4): LocalClient is 'local' with the role admin (the local sysop,
local_only commands allowed). NetSession, the core side of a network client (S3), is always 'net' with the role of
its login. The network code never builds a LocalClient (architecture test).

Tk-free, standard library only (Python >= 3.8).
"""
import itertools
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port import commands, queries
from core.ui_port.async_tickets import NO_CONNECTION, AsyncTickets
from core.ui_port.clients import MAX_OPEN_ASYNC, MAX_OPEN_CALLS, registry
from core.ui_port.roles import ROLES


def _no_done(ok, error, result):
    return None


CALL_TICKET_BASE = 1 << 40     # call_async tickets (5.2b) count from here: cancel() tells them from query tickets


class UiClient:
    """ the interface every client offers (LocalClient now, NetClient in S4). origin is a class constant of each
    kind of client, never a parameter (M4) """
    origin = None
    role = 'viewer'
    client_id = ''

    def query(self, name: str, /, **args):
        raise NotImplementedError

    def call(self, name: str, /, **args) -> int:
        raise NotImplementedError

    def subscribe(self, handler, kinds=None, name: str = None):
        raise NotImplementedError

    def query_async(self, name: str, args=None, done=None, owner=None) -> int:
        raise NotImplementedError

    def call_async(self, name: str, args=None, done=None, owner=None) -> int:
        raise NotImplementedError

    def snapshot_versions(self, names) -> dict:
        raise NotImplementedError

    def cancel(self, ticket: int):
        raise NotImplementedError

    def cancel_owner(self, owner):
        raise NotImplementedError

    def poll(self) -> int:
        raise NotImplementedError

    def unsubscribe(self, sub):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError


class _CoreSideClient(UiClient):
    """ a client served in this process: the id comes from the core's registry (M2) """

    def __init__(self, core, role: str, account: str = ''):
        if role not in ROLES:
            raise ValueError(f'unknown role {role!r}')
        self._core = core
        self.role = role
        self.client_id = registry(core).register(self.origin, role, account=account).id
        self._subs = []

    def query(self, name: str, /, **args):
        return queries.run_query(self._core, self.origin, self.role, name, args, client=self.client_id)

    def snapshot_version(self, name: str) -> int:
        """ the version of a snapshot (0 before the first build) - cheap test whether to read it again """
        snaps = getattr(self._core, 'ui_snapshots', None)
        return snaps.get(name)[0] if snaps is not None else 0

    def snapshot_versions(self, names) -> dict:
        """ fern_gui.md 5.1b: {name: version} of the snapshots this client may read (others missing) """
        return queries.snapshot_versions(self._core, self.origin, self.role, names)

    def call(self, name: str, /, **args) -> int:
        return commands.dispatch(self._core, self.origin, self.role, name, args, client=self.client_id)

    def subscribe(self, handler, kinds=None, name: str = None):
        """ handler(kind, fields) in the calling thread (drain it there); job_done only of this client's jobs,
        only the kinds its role may see (M1) """
        events = getattr(self._core, 'ui_events', None)
        if events is None:
            raise RuntimeError('the core has no UI event bus')
        rec = registry(self._core).get(self.client_id)
        if rec is None:
            raise RuntimeError(f'{self.client_id}: closed')
        sub = events.subscribe(handler, name=name or self.client_id, client=self.client_id, kinds=kinds,
                               role=rec.role, origin=rec.origin, record=rec)     # PRIO 137 (secret_gate)
        self._subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        events = getattr(self._core, 'ui_events', None)
        if events is not None:
            events.unsubscribe(sub)
        if sub in self._subs:
            self._subs.remove(sub)

    def close(self):
        for sub in list(self._subs):
            self.unsubscribe(sub)
        registry(self._core).drop(self.client_id)


class LocalClient(_CoreSideClient):
    """ the user interface in the same process: the local sysop, role admin """
    origin = 'local'

    def __init__(self, core, role: str = 'admin'):
        super().__init__(core, role)
        self._tickets = AsyncTickets(MAX_OPEN_ASYNC[self.origin])
        self._calls = AsyncTickets(MAX_OPEN_CALLS[self.origin])     # call_async: own limit, no deadline
        self._call_keys = itertools.count(1)

    def query_async(self, name: str, args=None, done=None, owner=None) -> int:
        """ S3.4c (fern_gui.md §5.1a): a ticket (> 0); done(ok, error, value) comes exactly once in a later
        poll() - a snapshot in the next one, a job when it ended (deadline ASYNC_DEADLINE_S, slow SLOW_DEADLINE_S;
        R73: not JOB_WAIT_S, the limit of a blocking wait - a long core round let every answer run out).
        0 when refused at once (unknown name, arguments, limit): no done then. Never waits, never raises for the
        query (only for a done or owner that is no callable or key) """
        q = queries.QUERIES.get(name)
        slow = q is not None and bool(q.slow)
        shown = q.name if q is not None else '(unregistered)'     # the log names only registered queries (F2)
        ticket = self._tickets.new(name, done, owner,
                                   queries.SLOW_DEADLINE_S if slow else queries.ASYNC_DEADLINE_S)
        if not ticket:
            log_throttled(logger, logging.WARNING, ('ui_async_full', self.client_id, shown),
                          f"UI queries: '{shown}' of {self.client_id} refused: too many open queries")
            return 0
        tickets = self._tickets
        try:
            way, value = queries.submit_query(
                self._core, self.origin, self.role, name, dict(args or {}), client=self.client_id,
                deliver=lambda ok, error, val: tickets.answer(ticket, ok, error, val))
        except queries.QueryRefused as ex:
            tickets.drop(ticket)
            if 'too many open queries' not in str(ex):      # the core's limit: it logged ui_async_full already
                text = str(ex) if q is not None else 'unknown query'
                log_throttled(logger, logging.WARNING, ('ui_async_refused', self.client_id, shown),
                              f"UI queries: query_async '{shown}' refused: {text}")
            return 0
        if way == 'value':
            tickets.answer(ticket, True, '', value)
        elif way == 'failed':           # R73: an any_thread query that failed here - as a failed job
            tickets.answer(ticket, False, value, None)
        else:                   # R69: a ticket given up frees the core's place too (queries.give_up)
            client_id, job_id = self.client_id, value
            tickets.on_give_up(ticket, lambda: queries.give_up(client_id, job_id))
        return ticket

    def call_async(self, name: str, args=None, done=None, owner=None) -> int:
        """ fern_gui.md 5.2b: a ticket (> 0; from CALL_TICKET_BASE on, apart from the query_async tickets);
        done(ok, error, result) exactly once in a later poll() when the command ended. 0 when refused at once
        (unknown name, arguments, role, limit, the same command still waiting): no done then. Never waits """
        shown = name if name in commands.COMMANDS else '(unregistered)'
        if done is None:
            done = _no_done                 # fire and forget: the ticket still counts and ends (5.2b)
        # a key of its own per ticket: no hold-back by name, no deadline while the core runs (5.2b)
        no = self._calls.new(f'call#{next(self._call_keys)}', done, owner, float('inf'))
        if not no:
            log_throttled(logger, logging.WARNING, ('ui_call_async_refused', self.client_id, shown, 'full'),
                          f"UI commands: call_async '{shown}' of {self.client_id} refused: too many open commands")
            return 0
        calls = self._calls
        try:
            commands.dispatch(self._core, self.origin, self.role, name, dict(args or {}), client=self.client_id,
                              on_end=lambda ok, error, result: calls.answer(no, ok, error, result))
        except commands.CommandRefused as ex:
            calls.drop(no)
            log_throttled(logger, logging.WARNING, ('ui_call_async_refused', self.client_id, shown),
                          f"UI commands: call_async '{shown}' refused: {ex if shown == name else 'unknown command'}")
            return 0
        return CALL_TICKET_BASE + no

    def cancel(self, ticket: int):
        if ticket >= CALL_TICKET_BASE:
            self._calls.cancel(ticket - CALL_TICKET_BASE)
        else:
            self._tickets.cancel(ticket)

    def cancel_owner(self, owner):
        self._tickets.cancel_owner(owner)
        self._calls.cancel_owner(owner)

    def poll(self) -> int:
        return self._tickets.poll() + self._calls.poll()

    def close(self):
        """ KOORDINATION>CORE-120 (fern_gui.md 5.1a): every open ticket gets its done(False, NO_CONNECTION) exactly
        once, here in the closing thread (the Tk thread for the GUI), like a lost connection; then the book is
        empty and a late answer of the core is dropped. Before, the tickets were cleared without done: a window
        waiting for its answer never asked again (routing window frozen, a statistics request on its way forever) """
        self._tickets.fail_all(NO_CONNECTION)
        self._calls.fail_all(NO_CONNECTION)
        try:
            self._tickets.poll()        # done calls; an exception of one is logged by poll, never raised
            self._calls.poll()
        finally:
            self._tickets.clear()
            self._calls.clear()
        super().close()


class NetSession(_CoreSideClient):
    """ the core side of one network client (S3 builds the transport on it): origin 'net' fixed, the role from
    its login - never 'local', never more than the login gave (M4) """
    origin = 'net'

    def __init__(self, core, role: str, account: str = ''):
        """ account: the login's call - the open limits count per account (SECURITY>CORE-48 MUSS 1) """
        super().__init__(core, role, account)

    # S4 secret_read (core/ui_port/secret_gate.py): the user chose "show" - the answer unredacted (leaks.NEVER_READ
    # stays '***'), audited, at most secret_gate.READS_PER_HOUR an hour; StepUpRequired while gui.step_up is on and
    # no step-up holds. Without these every answer stays redacted (421)
    def query_reveal(self, name: str, /, **args):
        return queries.run_query(self._core, self.origin, self.role, name, args, client=self.client_id, reveal=True)

    def call_reveal(self, name: str, /, **args) -> int:
        return commands.dispatch(self._core, self.origin, self.role, name, args, client=self.client_id,
                                 reveal=True)
