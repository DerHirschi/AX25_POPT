"""
S2 (Fern-GUI, §3.1): UiClient - the only object a user interface knows of the core.

    client = LocalClient(core, client_id='gui1')            # same process (S2); NetClient over the network (S4)
    rows = client.query('channels')                         # snapshot: frozen, read without a lock
    row = client.query('channel', ch_id=3)                  # short job: waits at most 0.5 s
    job_id = client.call('chan.set_rnr', ch_id=3, on=True)  # command: queued, result as job_done (tag=client_id)
    sub = client.subscribe(handler, kinds={'channel_changed', 'job_done'})
    client.close()

name is positional only: a command or query may have an argument called 'name' (alarm.reset).
Errors: CommandRefused / QueryRefused (not allowed, unknown, wrong arguments), QueryTimeout (core busy). A command
never runs in the caller's thread and never returns a live object; neither does a query (copies of plain data).

The LocalClient is 'local' (local_only commands allowed) and has the role admin: the local sysop. A NetClient
gets origin 'net' and the role of its login.

Tk-free, standard library only (Python >= 3.8).
"""
from core.ui_port import commands, queries
from core.ui_port.commands import ROLES


class UiClient:
    """ the interface every client offers (LocalClient now, NetClient in S4) """
    origin = 'local'
    role = 'admin'
    client_id = 'gui'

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


class LocalClient(UiClient):
    origin = 'local'

    def __init__(self, core, client_id: str = 'gui1', role: str = 'admin'):
        if role not in ROLES:
            raise ValueError(f'unknown role {role!r}')
        self._core = core
        self.client_id = str(client_id)
        self.role = role
        self._subs = []

    def query(self, name: str, /, **args):
        return queries.run_query(self._core, self.role, name, args, client=self.client_id)

    def snapshot_version(self, name: str) -> int:
        """ the version of a snapshot (0 before the first build) - cheap test whether to read it again """
        snaps = getattr(self._core, 'ui_snapshots', None)
        return snaps.get(name)[0] if snaps is not None else 0

    def call(self, name: str, /, **args) -> int:
        return commands.dispatch(self._core, self.origin, self.role, name, args, client=self.client_id)

    def subscribe(self, handler, kinds=None, name: str = None):
        """ handler(kind, fields) in the calling thread (drain it there); job_done only of this client's jobs """
        events = getattr(self._core, 'ui_events', None)
        if events is None:
            raise RuntimeError('the core has no UI event bus')
        sub = events.subscribe(handler, name=name or self.client_id, client=self.client_id, kinds=kinds)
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
