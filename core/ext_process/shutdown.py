"""
ShutdownStep for the external process manager (core/shutdown_steps.py).

At PoPT exit (port_id None) all instances PoPT started itself get terminate();
after the 5 s deadline of the ShutdownCoordinator the rest is killed.
Foreign instances are never touched (user decision P-15).
Port reinit (port_id set) does not stop processes: the KISSTCP port only
reconnects to the running instance.
"""
from core.shutdown_steps import ShutdownStep


class ExtProcessShutdownStep(ShutdownStep):
    name = 'ext_process'

    def __init__(self, manager):
        self._manager = manager

    def begin(self, port_id=None):
        if port_id is None:
            self._manager.begin_shutdown()

    def pending(self, port_id=None):
        if port_id is not None:
            return []
        return [f"External program {n}" for n in self._manager.pending_shutdown()]

    def force(self, port_id=None):
        if port_id is None:
            self._manager.force_shutdown()
            self._manager.stop_supervisor()
