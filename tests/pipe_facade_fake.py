"""Fake facade for the pipe tool window (Fern-S2 I, KOORDINATION>GUI-2-64): pipe.cfgs, pipe.of, the commands
pipe.save / attach / remove / detach answered by the real functions of core/pipe_ui_port.py on the test's fake core
(pipe_manager, connections, api), ports and port_calls as the core answers them. A command runs at once; its
job_done reaches the window at its next drain (tasker), like the real facade."""
from core.ui_port.jobs import JobFailed
from fake_ui_client import FakeUiClient


class PipeFacade(FakeUiClient):
    """ core: pipe_manager, get_all_connections(), api.get_stat_calls_fm_port, get_all_ports() """

    def __init__(self, core):
        from core import pipe_ui_port as pu
        self.core = core
        self._fns = {'pipe.save': pu._save, 'pipe.attach': pu._attach, 'pipe.remove': pu._remove,
                     'pipe.detach': pu._detach}
        super().__init__(queries={
            'pipe.cfgs': lambda: pu._cfgs(core),
            'pipe.of': lambda ch_id: pu._of(core, ch_id),
            'ports': lambda: {pid: {'port_id': pid, 'virtual': False, 'running': True}
                              for pid in core.get_all_ports()},
            'port_calls': lambda port_id: [str(c) for c in core.api.get_stat_calls_fm_port(port_id)],
        })

    def call(self, name, /, **args) -> int:
        job = super().call(name, **args)
        fnc = self._fns.get(name)
        if fnc is None:
            return job
        try:
            fnc(self.core, **args)
        except (JobFailed, ValueError) as ex:
            self.finish(ok=False, error=str(ex), job_id=job)
        else:
            self.finish(ok=True, job_id=job)
        return job
