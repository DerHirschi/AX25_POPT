"""
S2 (Fern-GUI, §3.1): UiClient - the only object a user interface knows of the core.

    client = LocalClient(core)                              # same process (S2); NetClient over the network (S4)
    client.client_id                                        # issued by the core ('local1'), never chosen (M2)
    rows = client.query('channels')                         # snapshot: frozen, read without a lock
    row = client.query('channel', ch_id=3)                  # short job: waits at most 0.5 s
    job_id = client.call('chan.set_rnr', ch_id=3, on=True)  # command: queued, result as job_done (tag=client_id)
    sub = client.subscribe(handler, kinds={'channel_changed', 'job_done'})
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
from core.ui_port import commands, queries
from core.ui_port.clients import registry
from core.ui_port.roles import ROLES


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

    def unsubscribe(self, sub):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError


class _CoreSideClient(UiClient):
    """ a client served in this process: the id comes from the core's registry (M2) """

    def __init__(self, core, role: str):
        if role not in ROLES:
            raise ValueError(f'unknown role {role!r}')
        self._core = core
        self.role = role
        self.client_id = registry(core).register(self.origin, role).id
        self._subs = []

    def query(self, name: str, /, **args):
        return queries.run_query(self._core, self.origin, self.role, name, args, client=self.client_id)

    def snapshot_version(self, name: str) -> int:
        """ the version of a snapshot (0 before the first build) - cheap test whether to read it again """
        snaps = getattr(self._core, 'ui_snapshots', None)
        return snaps.get(name)[0] if snaps is not None else 0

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
                               role=rec.role, origin=rec.origin)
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


class NetSession(_CoreSideClient):
    """ the core side of one network client (S3 builds the transport on it): origin 'net' fixed, the role from
    its login - never 'local', never more than the login gave (M4) """
    origin = 'net'

    def __init__(self, core, role: str):
        super().__init__(core, role)
