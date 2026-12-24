"""
Helper for the area tests of DEV-GUI-2 (Fern-S2 D/E/I): run a command of the facade with LocalClient and give its
job_done back (fast jobs in this thread, slow ones from the worker, the events drained here like the core tasker).
"""
import threading
import time

from core.ui_port.client import LocalClient
from test_ui_port_s2_facade import Rec


class JobsMixin:
    def setup_facade(self, core):
        self.core = core
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()          # queries run inline (tasker thread)
        self.admin = LocalClient(core)
        self.operator = LocalClient(core, role='operator')
        self.viewer = LocalClient(core, role='viewer')
        self.rec = Rec()
        for client in (self.admin, self.operator, self.viewer):
            client.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, client, name, /, **args):
        job_id = client.call(name, **args)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            self.core.ui_jobs.run_fast()
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done' and f.get('id') == job_id]
            if done:
                return done[-1]
            time.sleep(0.01)
        raise AssertionError(f'{name}: no job_done within 5 s')
