"""Fern-S2 order 7: a test bench for the User-DB windows - they reach the User-DB only through the facade
(gui/UserDB/userdb_access -> UserDB/userdb_ui_port). attach_facade() gives a stand-in main window what the real
one has: a UiClient on a fake core that holds the test's User-DB (and APRS object), and the Tk collector that hands
job_done to the windows' callbacks (core_call_then). Commands run at once in the calling (test) thread, slow ones
waited for, so a test reads the result right after the click as before. Tk-free; calls invented (MD<n>xxx)."""
import threading
import time

from core.ui_port import LocalClient
from test_ui_port_s2_facade import fake_core

WAIT_S = 5.0


class SyncClient(LocalClient):
    """ LocalClient whose commands have run (and their job_done reached the collector) when call() returns """

    def __init__(self, core, role: str = 'admin'):
        super().__init__(core, role)
        self._done = set()
        self._sub = core.ui_events.subscribe(self._seen, name='bench_job_done')

    def _seen(self, kind, fields):
        if kind == 'job_done':
            self._done.add(fields.get('id'))

    def call(self, name: str, /, **args) -> int:
        job = super().call(name, **args)
        if job:
            self.pump(job)
        return job

    def pump(self, job: int):
        """ runs the queued jobs until job is done; then the collector delivers its job_done (callbacks) """
        end = time.monotonic() + WAIT_S
        while job not in self._done and time.monotonic() < end:
            self.core_jobs.run_fast()
            self._sub.drain(1.0, 1000)
            if job not in self._done:
                time.sleep(0.005)               # a slow job in the worker thread
        # the answer reaches its callback when core_call_then registers it (_Waiters)
        if job not in self._done:
            raise AssertionError(f'job {job} without job_done within {WAIT_S} s')

    @property
    def core_jobs(self):
        return self._core.ui_jobs


class _Waiters(dict):
    """ job_waiters of the collector: core_call_then registers its callback after call() returned - here the job
        has run by then and its job_done reached the collector already (same thread: delivered at once), so it
        is kept and handed over as soon as the callback is there """

    def __init__(self, collector):
        super().__init__()
        self.early = {}
        handle = collector._ev_job_done

        def job_done(fields):
            if fields.get('id') in self:
                handle(fields)
            else:
                self.early[fields.get('id')] = fields
        collector._ev_job_done = job_done
        self._handle = handle

    def __setitem__(self, job, done):
        super().__setitem__(job, done)
        fields = self.early.pop(job, None)
        if fields is not None:
            self._handle(fields)


def attach_facade(main_win, udb, aprs=None):
    """ main_win (a stand-in) gets ui_client and ui_collector over a fake core with udb; returns the core """
    import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* queries and commands
    from gui.guiMain.ui_events_tk import TkUiCollector
    core = fake_core()
    core.get_userDB = lambda: udb
    core.get_aprs_ais = lambda: aprs
    core.ui_tasker_thread = threading.current_thread()       # queries run inline (the tasker is this thread)
    main_win.ui_collector = TkUiCollector(main_win, core.ui_events)
    main_win.ui_collector.job_waiters = _Waiters(main_win.ui_collector)
    main_win.ui_client = SyncClient(core)
    main_win.facade_core = core
    return core


def map_now(win, timeout: float = 10.0):
    """ R75 TW-P147-7: the overview window draws its markers after the first picture, from an async answer; here
        at once - the map asked now and the core rounds run until the answer is drawn """
    import time
    from test_ui_port_s2_facade import tasker_round
    if getattr(win, '_map_job', None) is not None:
        win.after_cancel(win._map_job)
        win._map_job = None
    drawn = []
    orig = win._draw_points

    def draw(points, total):
        orig(points, total)
        drawn.append(1)
    win._draw_points = draw
    try:
        win._update_map()
        end = time.monotonic() + timeout
        rw = win._root_win
        while not drawn and time.monotonic() < end:
            tasker_round(rw.facade_core)
            rw.ui_collector.drain()
            win.update()
    finally:
        del win._draw_points
    assert drawn, 'the map was not drawn'
    return win


def facade_for(udb, aprs=None):
    """ the window side (gui/UserDB/userdb_access.UserDbAccess) over a fake core holding udb - for a test that gave
        a window part the User-DB directly (USER_DB patched) and now hands it gui.user_db """
    from types import SimpleNamespace
    from gui.UserDB.userdb_access import UserDbAccess
    owner = SimpleNamespace()
    attach_facade(owner, udb, aprs)
    return UserDbAccess(owner)
