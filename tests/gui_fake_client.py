"""Test helper (Fern-GUI S2, main window): a UiClient with fixed channel rows instead of a core. Calls MD<n>xxx only.

    client = FakeUiClient({3: {'to_call': 'MD2ABC'}})
    win = SimpleNamespace(ui_client=client, ...)
    client.calls      -> [(command, args)]
    client.queries    -> [(query, args)]
    FakeUiClient(ports={0: {'name': 'MD-P0'}})      the 'ports' snapshot
    channel_detail: the channel row plus 'userdb' (a row field 'userdb' of the test, else None)
"""
from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused


def row(ch_id, **fields):
    """ a channel row like the core's query 'channel' (only the fields a test needs, the rest neutral) """
    base = {'ch_id': ch_id, 'my_call': 'MD1XYZ', 'to_call': 'MD2ABC', 'port_id': 0, 'is_link': False,
            'digi_call': '', 'cli_type': '', 'bell': False, 'rnr': False}
    base.update(fields)
    return base


class FakeUiClient(UiClient):
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, channels=None, refuse=(), ports=None):
        self.channels = {int(k): (v if 'ch_id' in v else row(int(k), **v)) for k, v in (channels or {}).items()}
        self.ports = {int(k): dict(v, port_id=int(k)) for k, v in (ports or {}).items()}
        self.refuse = set(refuse)
        self.calls, self.queries = [], []
        self.version = 1
        self.closed = False

    def set_channels(self, channels):
        self.channels = {int(k): (v if 'ch_id' in v else row(int(k), **v)) for k, v in channels.items()}
        self.version += 1

    def snapshot_version(self, name):
        return self.version

    def query(self, name, /, **args):
        self.queries.append((name, args))
        if name == 'channels':
            return {ch_id: dict(r) for ch_id, r in self.channels.items()}
        if name == 'channel':
            r = self.channels.get(args.get('ch_id'))
            return dict(r) if r is not None else None
        if name == 'channel_detail':
            r = self.channels.get(args.get('ch_id'))
            return dict(r, userdb=r.get('userdb')) if r is not None else None
        if name == 'ports':
            return {port_id: dict(r) for port_id, r in self.ports.items()}
        raise CommandRefused(f'unknown query {name!r}')

    def call(self, name, /, **args):
        if name in self.refuse:
            raise CommandRefused(f'{name}: refused')
        self.calls.append((name, args))
        return len(self.calls)

    def close(self):
        self.closed = True


class CoreRowsClient(UiClient):
    """ a UiClient whose channel queries run the core's own row builders (core.ui_port) over fake connections, so a
    window test reads exactly the rows the core would give - no core, no job runner:

        client = CoreRowsClient(lambda: {1: conn})       # {ch_id: connection-like object}
        client = CoreRowsClient(dict, port_manager=pm, get_mh=lambda: mh)   # more of the core, by attribute
        client = CoreRowsClient(get, run_commands=True)  # commands run the core's code too (at once, no job)
    Snapshots are built again on every read (version goes up each time); commands are recorded in client.calls.
    The core stand-in stays the same object, so the streams (qso, monitor) keep their state between reads.
    """
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, get_conns, run_commands=False, **core_attrs):
        import core.ui_port  # noqa: F401  (registers every query)
        self._get_conns = get_conns
        self.run_commands = run_commands
        self.calls, self.queries = [], []
        self.version = 0
        self.core = type('_CoreStub', (), {'get_all_connections': lambda _self: dict(self._get_conns() or {})})()
        for name, value in core_attrs.items():
            setattr(self.core, name, value)

    def _core(self):
        return self.core

    def snapshot_version(self, name):
        self.version += 1
        return self.version

    def query(self, name, /, **args):
        from core.ui_port.queries import QUERIES
        self.queries.append((name, args))
        q = QUERIES.get(name)
        if q is None:
            raise CommandRefused(f'unknown query {name!r}')
        if getattr(q, 'with_client', False):
            # a query that asks who calls (qso, PRIO 108): the local window, as the real UiClient is
            from core.ui_port.clients import registry
            if getattr(self, '_local_id', None) is None:
                self._local_id = registry(self._core()).register('local', 'admin').id
            return q.fnc(self._core(), client=self._local_id, **args)
        return q.fnc(self._core(), **args)

    def call(self, name, /, **args):
        self.calls.append((name, args))
        if self.run_commands:
            from core.ui_port.commands import COMMANDS
            cmd = COMMANDS.get(name)
            if cmd is None:
                raise CommandRefused(f'unknown command {name!r}')
            core = self._core()
            client_id = None
            if cmd.with_client:     # as the dispatcher: the id of a client the core issued (local GUI: admin)
                from core.ui_port.clients import registry
                reg = registry(core)
                client_id = self.client_id if reg.get(self.client_id) is not None else None
                if client_id is None:
                    client_id = reg.register(self.origin, self.role).id
                    self.client_id = client_id
            cmd.call(core, client_id, cmd.check_args(args, 'local'))
        return len(self.calls)

    def close(self):
        pass
