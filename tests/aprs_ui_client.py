"""Test helper (Fern-GUI S2 order 5, APRS windows): a UiClient that answers with the core's own query and command
handlers (core/ui_port, ax25aprs/aprs_ui_port) over a fake core - no job runner, no Tk. Calls MD<n>xxx only.

    core = aprs_core(ais)                       fake_core() with get_aprs_ais, ports 1 (radio) and 2 (Telnet)
    client = AprsUiClient(core)
    win = SimpleNamespace(ui_client=client, cfg_mirror=CfgMirror(client=client))
    client.calls      -> [(command, args)]  (cfg.set is recorded, not applied; commands run at once unless
                         run_commands=False)
    client.queries    -> [(query, args)]
"""
from types import SimpleNamespace

from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused
from core.ui_port.plain import plain
from test_ui_port_s2_facade import fake_core


def aprs_core(ais, calls=None):
    import ax25aprs.aprs_ui_port  # noqa: F401  (registers aprs.*)
    import core.ui_port  # noqa: F401  (registers the core's own queries)
    core = fake_core()
    core.get_aprs_ais = lambda: ais
    core.port_manager = SimpleNamespace(ax25_ports={
        1: SimpleNamespace(portname='MD-P1', port_typ='KISSSER', device_is_running=True, _port_cfg={},
                           connections={}),
        2: SimpleNamespace(portname='MD-T2', port_typ='TELNET', device_is_running=True, is_virtual_port=True,
                           _port_cfg={}, connections={})})
    core.api.get_stat_calls_fm_port = lambda port_id: list((calls or {}).get(port_id, []))
    return core


class AprsUiClient(UiClient):
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, core, run_commands=True):
        self.core = core
        self.run_commands = run_commands
        self.calls, self.queries = [], []
        self.version = 0
        self.closed = False

    def snapshot_version(self, name):
        self.version += 1               # every read builds the snapshot again
        return self.version

    def query(self, name, /, **args):
        from core.ui_port import QUERIES
        self.queries.append((name, dict(args)))
        q = QUERIES.get(name)
        if q is None:
            raise CommandRefused(f'unknown query {name!r}')
        return plain(q.fnc(self.core, **args))

    def call(self, name, /, **args):
        from core.ui_port import COMMANDS
        self.calls.append((name, dict(args)))
        c = COMMANDS.get(name)
        if c is None:
            raise CommandRefused(f'unknown command {name!r}')
        if self.run_commands and name not in ('cfg.set', 'cfg.set_many'):
            c.fnc(self.core, **args)
        return len(self.calls)

    def close(self):
        self.closed = True
