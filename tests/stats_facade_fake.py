"""Fake facade for the statistics window (Fern-S2 order 8, KOORDINATION>GUI-2-62): stats.* answered by the real
functions of core/statistics/stats_ui_port.py (DEV-Statistik) on the test's core, so the window sees exactly the
plain data the facade hands out and rebuilds it with FacadeHub. Commands run at once (stats.port_reset, stats.audit_export_restart)."""
from core.statistics.hub import CACHE_MAX_AGE
from fake_ui_client import FakeUiClient


class StatsFacade(FakeUiClient):

    def __init__(self, core):
        from core.statistics import stats_ui_port as sp
        super().__init__(queries={
            'stats.providers': lambda: sp._providers(core),
            'stats.describe': lambda provider: sp._describe(core, provider),
            # max_age as the real query (7629c5b3a, default the hub's CACHE_MAX_AGE; range checked by _cached)
            'stats.cached': lambda kind, provider='', args=None, max_age=CACHE_MAX_AGE:
                sp._cached(core, kind, provider, dict(args or {}), float(max_age)),
        })
        self._core = core
        self._sp = sp

    def call(self, name, /, **args) -> int:
        job_id = super().call(name, **args)
        if name == 'stats.port_reset':
            self._sp._port_reset(self._core)
        elif name == 'stats.audit_export_restart':     # ordered from DEV-Statistik (GUI-2>STATISTIK-6)
            self._core.get_statistics().restart_audit_export()
        self.finish(ok=True, job_id=job_id)
        return job_id


def stats_facade(core):
    """ for root_win.get_ui_client in the window tests (core: has get_statistics, maybe get_mh) """
    return StatsFacade(core)
