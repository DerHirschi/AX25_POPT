"""Test helper (Fern-GUI S2 order 5, APRS windows): a UiClient that answers with the core's own query and command
handlers (core/ui_port, ax25aprs/aprs_ui_port) over a fake core - no job runner, no Tk. Calls MD<n>xxx only.

    core = aprs_core(ais)                       fake_core() with get_aprs_ais, ports 1 (radio) and 2 (Telnet)
    client = AprsUiClient(core)
    win = SimpleNamespace(ui_client=client, cfg_mirror=CfgMirror(client=client))
    client.calls      -> [(command, args)]  (cfg.set is recorded, not applied; commands run at once unless
                         run_commands=False)
    client.queries    -> [(query, args)]
    gui = aprs_gui(client)                      main window stand-in (ui_client, cfg_mirror, job waiters, manager)
    client.deliver(gui)                         job_done of the commands run so far -> core_call_then's done()
    AprsUiClient(core, slow_jobs=True)          slow queries answer with a job id like the core (R58
                                                aprs.mon_text); deliver() hands their result to core_query_try's
                                                done(ok, error, result). Default: the answer at once (R54 tests)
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


def aprs_gui(client, **extra):
    """ the main window as the APRS windows see it: UiClient, CfgMirror, job waiters, toplevel manager """
    from cfg.cfg_mirror import CfgMirror
    manager = SimpleNamespace(aprs_pn_msg_frame=[], aprs_pn_msg_win=None, aprs_mon_win=None)
    collector = SimpleNamespace(job_waiters={}, result_waiters={},
                                results_of=lambda c: getattr(c, 'slow_jobs', False))
    gui = SimpleNamespace(ui_client=client, cfg_mirror=CfgMirror(client=client), ui_collector=collector,
                          toplevel_manager=manager)
    for key, value in extra.items():
        setattr(gui, key, value)
    return gui


class AprsUiClient(UiClient):
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, core, run_commands=True, on_cfg_set=None, slow_jobs=False):
        self.core = core
        self.slow_jobs = slow_jobs
        self.slow_results = {}          # job id -> (ok, error, result) until deliver()
        self._slow_ids = iter(range(100001, 10 ** 9))
        self.on_cfg_set = on_cfg_set    # (area, value) of every cfg.set, e.g. to keep it in a fake config
        self.run_commands = run_commands
        self.calls, self.queries = [], []
        self.results = {}               # job id -> (ok, error) until deliver()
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
        if not (self.slow_jobs and q.slow):
            return plain(q.fnc(self.core, **args))
        job = next(self._slow_ids)
        try:
            self.slow_results[job] = (True, '', plain(q.fnc(self.core, **q.check_args(args))))
        except Exception as ex:         # noqa: BLE001 - as the job runner: job_done with ok False
            self.slow_results[job] = (False, str(ex), None)
        return job

    def call(self, name, /, **args):
        from core.ui_port import COMMANDS
        self.calls.append((name, dict(args)))
        c = COMMANDS.get(name)
        if c is None:
            raise CommandRefused(f'unknown command {name!r}')
        args = c.check_args(args)       # types and names as the real dispatch checks them
        job = len(self.calls)
        if self.run_commands and name not in ('cfg.set', 'cfg.set_many'):
            try:
                c.call(self.core, self._issued_id() if c.with_client else None, args)
                self.results[job] = (True, '')
            except Exception as ex:     # noqa: BLE001 - as the job runner: a failed job is a job_done with ok False
                self.results[job] = (False, str(ex))
        else:
            if name == 'cfg.set' and self.on_cfg_set is not None:
                self.on_cfg_set(args['area'], args['value'])
            self.results[job] = (True, '')
        return job

    def _issued_id(self):
        """ as the dispatcher: a with_client command gets the id of a client the core issued (local GUI: admin;
        without it sched.trigger of an FWD/CMD entry counts as below admin, 867fff7b1) """
        from core.ui_port.clients import registry
        reg = registry(self.core)
        if reg.get(self.client_id) is None:
            self.client_id = reg.register(self.origin, self.role).id
        return self.client_id

    def deliver(self, gui):
        """ the job_done frames: done(ok, error) of core_call_then, oldest first """
        waiters = gui.ui_collector.job_waiters
        results, self.results = self.results, {}
        for job, (ok, error) in sorted(results.items()):
            done = waiters.pop(job, None)
            if done is not None:
                done(ok, error)
        waiters = getattr(gui.ui_collector, 'result_waiters', {})
        slow, self.slow_results = self.slow_results, {}
        for job, (ok, error, result) in sorted(slow.items()):
            done = waiters.pop(job, None)
            if done is not None:
                done(ok, error, result)

    def close(self):
        self.closed = True
