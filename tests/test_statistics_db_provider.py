"""L18 (gap audit R42 T2): without a database the connection history dropped its oldest entries with only a log
line. Statistics provider 'database': KPIs and events in the overview, conditions, Notify once per cause; the
MH counts what the cap dropped; the hub asks the provider also while nobody looks (poll)."""
import string
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.constant import LANG_IND
from core.statistics import db_provider, hub as hub_mod
from core.statistics.db_provider import CAUSES, DbStateProvider
from core.statistics.hub import StatisticsHub
from tests.log_assert import assert_no_logs

T0 = 1_700_000_000.0


class FakeDb:
    def __init__(self, **state):
        self.state = {'ok': True, 'backend': 'sqlite', 'lost_since': None, 'reason': '', 'dropped': 0,
                      'fallback': ''}
        self.state.update(state)

    def db_state(self):
        return dict(self.state)


class FakeMh:
    def __init__(self, dropped=0, limit=50000, first=None):
        self.hist = {'in_db': not dropped, 'count': 10, 'limit': limit, 'dropped': dropped, 'first_drop': first}

    def conn_hist_store_state(self):
        return dict(self.hist)


def make(db, mh=None, now=T0):
    told = []
    prov = DbStateProvider(lambda: db, lambda: mh, clock=lambda: now,
                           notify=lambda cause, on, key, args: told.append((cause, on, key, dict(args))))
    return prov, told


class TestCauses(unittest.TestCase):
    def test_database_fine(self):
        prov, told = make(FakeDb(), FakeMh())
        kpis = {k.id: k for k in prov.kpis(T0 - 3600, T0)}
        self.assertEqual((kpis['db_ok'].value, kpis['db_ok'].severity), (1.0, 'ok'))
        self.assertEqual((kpis['conn_hist_cut'].value, kpis['conn_hist_cut'].severity), (0.0, 'ok'))
        self.assertEqual((prov.events(0, T0 + 1), prov.conditions(), told), ([], [], []))

    def test_no_database_from_start(self):
        prov, told = make(FakeDb(ok=False), FakeMh(limit=500))
        conds = prov.conditions()
        self.assertEqual([(c.key, c.severity, c.args) for c in conds], [('db_none', 'alarm', {'limit': 500})])
        self.assertEqual({k.id: k.severity for k in prov.kpis(0, T0 + 1)}['db_ok'], 'alarm')
        prov.poll()
        prov.events(0, T0 + 1)
        self.assertEqual([(t[0], t[1], t[2]) for t in told], [('db_none', True, 'stat_db_none')])   # once
        self.assertEqual([e.kind for e in prov.events(0, T0 + 1)], ['db_none'])

    def test_lost_in_operation_no_own_notify(self):
        db = FakeDb(ok=False, lost_since=T0 - 60, reason='server gone')
        prov, told = make(db, FakeMh())
        (ev,) = prov.events(0, T0 + 1)
        self.assertEqual((ev.kind, ev.ts, ev.args, ev.title_key), ('db_lost', T0 - 60, {'reason': 'server gone'},
                                                                   'stat_db_lost'))
        self.assertEqual(told, [])            # the loss itself is DEV-Core's message (L2)

    def test_conn_hist_cut_one_event_numbers_follow(self):
        mh = FakeMh(dropped=3, limit=5, first=T0 - 10)
        prov, told = make(FakeDb(ok=False), mh)
        prov.poll()
        mh.hist['dropped'] = 7
        prov.poll()
        cut = [e for e in prov.events(0, T0 + 1) if e.kind == 'conn_hist_cut']
        self.assertEqual([(e.ts, e.args['n']) for e in cut], [(T0 - 10, 3)])        # one event, at the first drop
        cond = {c.key: c for c in prov.conditions()}['conn_hist_cut']
        self.assertEqual((cond.args['n'], cond.since), (7, T0 - 10))
        self.assertEqual(sorted(t[0] for t in told), ['conn_hist_cut', 'db_none'])
        self.assertEqual({k.id: k.value for k in prov.kpis(0, T0 + 1)}['conn_hist_cut'], 7.0)

    def test_fallback_and_cause_gone(self):
        db = FakeDb(fallback='mysql_connector_missing')
        prov, _told = make(db, FakeMh())
        self.assertEqual([(c.key, c.severity) for c in prov.conditions()], [('db_fallback', 'warn')])
        self.assertEqual({k.id: k.severity for k in prov.kpis(0, T0 + 1)}['db_ok'], 'warn')
        db.state['fallback'] = ''
        self.assertEqual(prov.conditions(), [])
        self.assertEqual(len(prov.events(0, T0 + 1)), 1)      # the moment stays in the events

    def test_sources_missing(self):
        prov, _ = make(None, None)
        self.assertEqual(prov.available(), (False, 'stat_db_no_state'))
        self.assertEqual((prov.kpis(0, 1), prov.events(0, 1), prov.conditions()), ([], [], []))

    def test_source_failing_logged_not_raised(self):
        def boom():
            raise RuntimeError('x')
        prov = DbStateProvider(boom, boom)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(prov.available()[0], False)

    def test_notify_text_filled(self):
        sent = []
        with mock.patch('core.notify.alarm', side_effect=lambda cat, on, text, key='': sent.append(
                (cat, on, text, key))):
            db_provider._notify('conn_hist_cut', True, 'stat_db_conn_hist_cut', {'n': 4, 'limit': 9})
        (cat, on, text, key), = sent
        self.assertEqual((cat, on, key), ('database', True, 'conn_hist_cut'))
        self.assertIn('4', text)
        self.assertIn('9', text)
        self.assertNotIn('{', text)


class TestTexts(unittest.TestCase):
    def test_all_languages_same_fields(self):
        from fnc.str_fnc import get_strTab
        keys = [k for k, _sev in CAUSES.values()] + ['stat_area_db', 'stat_db_no_state', 'stat_m_db_state',
                                                     'stat_m_db_conn_hist_cut']
        for key in keys:
            fields = None
            for lang in range(len(LANG_IND)):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))
                got = {f for _l, f, _s, _c in string.Formatter().parse(text) if f}
                fields = got if fields is None else fields
                self.assertEqual(got, fields, (key, lang))

    def test_ok_unit(self):
        from gui.plots.statistic.fmt import fmt_value
        self.assertEqual((fmt_value(1.0, 'ok'), fmt_value(0.0, 'ok'), fmt_value(None, 'ok')), ('✔', '✘', '–'))


class TestMhCounts(unittest.TestCase):
    def test_cap_without_db_counted(self):
        from ax25.ax25_util import ax25Statistics as mod
        mh = mod.MH.__new__(mod.MH)
        mh._init_conn_hist_state([])
        mh.conn_hist_nodb_max = 3
        with mock.patch.object(mod, '_NODB_CAP_WARNED', [True]):        # the one WARNING is not this test's
            for n in range(5):
                mh.add_conn_hist({'n': n})
        state = mh.conn_hist_store_state()
        self.assertEqual((state['in_db'], state['count'], state['limit'], state['dropped']), (False, 3, 3, 2))
        self.assertIsNotNone(state['first_drop'])

    def test_with_db_nothing_dropped(self):
        from ax25.ax25_util import ax25Statistics as mod
        mh = mod.MH.__new__(mod.MH)
        mh._init_conn_hist_state([])
        mh._conn_hist_db = object()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            mh.add_conn_hist({'n': 1})
        self.assertEqual(mh.conn_hist_store_state()['dropped'], 0)


class TestHubPolls(unittest.TestCase):
    def test_idle_hub_polls(self):
        hit = threading.Event()

        class Prov(DbStateProvider):
            def poll(self):
                hit.set()
        hub = StatisticsHub(None, factories=())
        hub.register(Prov(lambda: FakeDb(), lambda: None))
        with mock.patch.object(hub_mod, 'POLL_S', 0.05):
            hub.start()
            try:
                self.assertTrue(hit.wait(3.0))
            finally:
                self.assertTrue(hub.stop(timeout=2.0))

    def test_registered_by_default(self):
        self.assertIn('core.statistics.db_provider:make', hub_mod.DEFAULT_PROVIDERS)
        self.assertIsNone(db_provider.make(None))

    def test_not_in_window_nav(self):
        """ no own tab (area 'system'): only overview KPIs/events """
        self.assertEqual(DbStateProvider.area, 'system')


if __name__ == '__main__':
    unittest.main()


class TestHeadless(unittest.TestCase):
    """ KOORDINATION>STATISTIK-49: without a statistics window nobody asked the hub, so poll() never ran and the
    database provider never reached Notify. With a core the hub thread runs from the start; the idle poll loads
    only the database provider. """

    def test_core_without_window_reaches_notify(self):
        from types import SimpleNamespace
        sent = []
        core = SimpleNamespace(get_database=lambda: FakeDb(ok=False), get_MH=FakeMh(limit=500))
        with mock.patch.object(hub_mod, 'POLL_S', 0.05), \
                mock.patch('core.notify.alarm', side_effect=lambda cat, on, text, key='': sent.append((cat, key))), \
                mock.patch('core.statistics.audit_export.maybe_start', return_value=None):
            hub = StatisticsHub(core)
            try:
                deadline = time.monotonic() + 5.0
                while not sent and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(sent[:1], [('database', 'db_none')])
                with hub._lock:
                    loaded = set(hub._providers)
                    pending = list(hub._pending)
                self.assertEqual(loaded, {'database'})                   # only the watching provider
                self.assertIn('core.statistics.port_provider:make', pending)
            finally:
                self.assertTrue(hub.stop(timeout=2.0))

    def test_without_core_no_thread(self):
        hub = StatisticsHub(None, factories=())
        self.assertIsNone(hub._thread)
