"""
PRIO 98 (200 ms bar, R67): a real LocalClient with its collector (tests/core_cfg_world) and queries of our own in
place of the core's, for the windows that read a query every round (gui/guiMain/ui_round.RoundQuery,
QueryCache): how often did the Tk thread wait (client.query), how often was it asked without waiting
(client.query_async), how often did the core answer.

    world = RoundWorld(test, {'ft.rows': lambda core: [...]})
    world = RoundWorld(test, {'mh.list': (lambda core, offset: [...], {'offset': (int, 0)})})   # with args (R68)
    world.main          # the main window (ui_client LocalClient admin, ui_collector)
    world.waited        # [name] of client.query calls (the Tk thread waited)
    world.sent          # [name] of client.query_async calls
    world.answered      # [name] the core's handler ran
    world.settle()      # the collector's drain until no ticket is open (the core's tasker runs in a thread)
"""
import threading
import time
from unittest import mock

from core.ui_port import queries
from core_cfg_world import CoreCfgWorld


class RoundWorld(CoreCfgWorld):
    def __init__(self, test, answers: dict):
        super().__init__(test, {})
        self.waited, self.sent, self.answered = [], [], []
        patch = mock.patch.dict(queries.QUERIES)
        patch.start()
        test.addCleanup(patch.stop)
        for name, fnc in answers.items():
            fnc, spec = fnc if isinstance(fnc, tuple) else (fnc, {})
            queries.QUERIES.pop(name, None)
            queries._register(name, self._counted(name, fnc), 'job', 'viewer', spec, local_only=False)
        client = self.main.ui_client
        query, query_async = client.query, client.query_async

        def waiting(name, *a, **kw):
            self.waited.append(name)
            return query(name, *a, **kw)

        def asked(name, *a, **kw):
            self.sent.append(name)
            return query_async(name, *a, **kw)
        client.query, client.query_async = waiting, asked
        self._stop = threading.Event()
        self._tasker = threading.Thread(target=self._tasker_loop, name='round-world-core', daemon=True)
        self._tasker.start()           # the core's tasker: a waiting query is answered while the Tk thread waits
        test.addCleanup(self._stop_tasker)

    def _tasker_loop(self):
        self.core.ui_tasker_thread = threading.current_thread()
        while not self._stop.is_set():
            self.core.ui_events.drain_owned()
            self.core.ui_jobs.run_fast()
            time.sleep(0.003)

    def _stop_tasker(self):
        self._stop.set()
        self._tasker.join(2.0)

    def _counted(self, name, fnc):
        def handler(core, **args):
            self.answered.append(name)
            return fnc(core, **args)
        handler.__doc__ = f'test query {name}'
        return handler

    def settle(self, budget: float = 2.0) -> bool:
        """ the collector's drain (the Tk thread's part) until no ticket is open; the core runs in its thread """
        end = time.time() + budget
        while time.time() < end:
            self.main.ui_collector.drain()
            if len(self.main.ui_client._tickets) == 0:
                self.main.ui_collector.drain()
                return True
            time.sleep(0.005)
        return False
