"""
Fern-GUI S3.4b points 3/4: kept answers (gui/guiMain/ui_query_cache.QueryCache) for stats.providers / stats.describe
(FacadeHub) and bbs.partner_states (BbsLink), invalid first by the event (stats_ready / bbs_changed), MAX_AGE_S as
the fall-back; renewed over query_async (S3.4c), delivered by the collector's drain (client.poll).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import ui_access
from gui.guiMain.ui_query_cache import MAX_AGE_S, REFRESH_MAX_S, QueryCache


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Backend:
    """ ask (waits) and ask_async (a ticket; done comes when the test delivers it) """
    def __init__(self, values=None, async_ok=True):
        self.values = dict(values or {})
        self.sync, self.sent = [], []
        self.async_ok = async_ok

    def ask(self, name, default, **args):
        self.sync.append((name, args))
        return self.values.get(name, default)

    def ask_async(self, name, args, done):
        if not self.async_ok:
            return 0
        self.sent.append((name, args, done))
        return len(self.sent)

    def deliver(self, i=-1, ok=True, value=None, error=''):
        name, _args, done = self.sent[i]
        done(ok, error, self.values.get(name) if value is None else value)


class TestQueryCache(unittest.TestCase):
    def setUp(self):
        self.clock, self.be = Clock(), Backend({'n': 'v1'})
        self.cache = QueryCache(self.be.ask, self.be.ask_async, clock=self.clock)

    def test_first_read_asks_then_kept(self):
        self.assertEqual(self.cache.get('n'), 'v1')
        for _ in range(30):
            self.assertEqual(self.cache.get('n'), 'v1')
        self.assertEqual(len(self.be.sync), 1)
        self.assertEqual(self.be.sent, [])

    def test_args_are_their_own_entry(self):
        self.cache.get('n', provider='a')
        self.cache.get('n', provider='b')
        self.cache.get('n', provider='a')
        self.assertEqual(self.be.sync, [('n', {'provider': 'a'}), ('n', {'provider': 'b'})])

    def test_event_makes_the_entry_invalid_at_once(self):
        """ the order of the coordination: an event invalidates the entry now, not after MAX_AGE_S """
        self.cache.get('n')
        self.be.values['n'] = 'v2'
        self.clock.t += 0.1                             # far below MAX_AGE_S
        self.assertEqual(self.cache.invalidate('n'), 1)
        self.assertEqual(len(self.be.sent), 1)          # asked again at once, without waiting
        self.assertEqual(self.cache.get('n'), 'v1')     # the last value until its answer (never waits)
        self.be.deliver()
        self.assertEqual(self.cache.get('n'), 'v2')
        self.assertEqual(len(self.be.sync), 1)          # no waiting ask after the first

    def test_event_without_async_asks_on_the_next_read(self):
        self.be.async_ok = False
        self.cache.get('n')
        self.be.values['n'] = 'v2'
        self.cache.invalidate('n')
        self.assertEqual(self.cache.get('n'), 'v2')     # invalid at once: the next read asks
        self.assertEqual(len(self.be.sync), 2)

    def test_lazy_event_sends_on_the_next_read(self):
        self.cache.get('n', provider='a')
        self.cache.get('n', provider='b')
        self.assertEqual(self.cache.invalidate('n', now=False, provider='a'), 1)
        self.assertEqual(self.be.sent, [])
        self.cache.get('n', provider='b')
        self.assertEqual(self.be.sent, [])              # b still valid
        self.assertEqual(self.cache.get('n', provider='a'), 'v1')
        self.assertEqual(len(self.be.sent), 1)
        self.assertEqual(len(self.be.sync), 2)          # never waited for the renewal

    def test_event_of_another_name_keeps_the_entry(self):
        self.cache.get('n')
        self.cache.invalidate('other')
        self.assertEqual(self.be.sent, [])
        self.cache.get('n')
        self.assertEqual(len(self.be.sync), 1)

    def test_max_age_is_the_fall_back(self):
        self.cache.get('n')
        self.be.values['n'] = 'v2'
        self.clock.t += MAX_AGE_S - 0.01
        self.assertEqual(self.cache.get('n'), 'v1')
        self.assertEqual(self.be.sent, [])
        self.clock.t += 0.02
        self.assertEqual(self.cache.get('n'), 'v1')     # renewed without waiting
        self.assertEqual(len(self.be.sent), 1)
        self.cache.get('n')
        self.assertEqual(len(self.be.sent), 1)          # one refresh on its way at a time
        self.be.deliver()
        self.assertEqual(self.cache.get('n'), 'v2')

    def test_an_answer_older_than_the_event_is_dropped(self):
        self.cache.get('n')
        self.clock.t += MAX_AGE_S + 1
        self.cache.get('n')                             # refresh 1 on its way
        self.be.values['n'] = 'v3'
        self.cache.invalidate('n')                      # refresh 2: the change came after refresh 1 was sent
        self.be.deliver(0, value='v2-old')
        self.assertEqual(self.cache.get('n'), 'v1')
        self.be.deliver(1)
        self.assertEqual(self.cache.get('n'), 'v3')

    def test_failed_answer_keeps_the_value_and_waits(self):
        self.cache.get('n')
        self.cache.invalidate('n')
        with mock.patch('gui.guiMain.ui_query_cache.log_throttled') as log:
            self.be.deliver(ok=False, value=None, error='refused')
        log.assert_called_once()
        self.assertEqual(self.cache.get('n'), 'v1')
        self.assertEqual(len(self.be.sent), 1)          # no hammering of a refusing core
        self.clock.t += MAX_AGE_S + 0.1
        self.cache.get('n')
        self.assertEqual(len(self.be.sent), 2)

    def test_lost_done_is_sent_again(self):
        self.cache.get('n')
        self.cache.invalidate('n')
        self.clock.t += REFRESH_MAX_S + 0.1
        self.cache.get('n')
        self.assertEqual(len(self.be.sent), 2)

    def test_close_drops_late_answers(self):
        self.cache.get('n')
        self.cache.invalidate('n')
        self.cache.close()
        self.be.deliver(value='late')
        self.assertFalse(self.cache.has('n'))

    def test_invalidate_cancels_the_ticket_on_its_way(self):
        """ CORE>GUI-37 KANN a: an event shower does not hold places of the 32 until JOB_WAIT_S """
        cancelled = []
        cache = QueryCache(self.be.ask, self.be.ask_async, cancelled.append, clock=self.clock)
        cache.get('n')
        cache.invalidate('n')
        cache.invalidate('n')
        cache.invalidate('n')
        self.assertEqual(cancelled, [1, 2])             # each older renewal cancelled, the newest is on its way
        self.be.deliver()
        cache.invalidate('n', now=False)
        self.assertEqual(cancelled, [1, 2])             # an answered ticket is not cancelled

    def test_close_cancels_its_tickets(self):
        """ CORE>GUI-37 KANN b: the owner is the main window - close cancels only the cache's own tickets """
        cancelled = []
        cache = QueryCache(self.be.ask, self.be.ask_async, cancelled.append, clock=self.clock)
        cache.get('n', provider='a')
        cache.get('n', provider='b')
        cache.invalidate('n')
        cache.close()
        self.assertEqual(sorted(cancelled), [1, 2])

    def test_late_done_of_a_closed_round_is_dropped(self):
        """ GUI-2 NIT 2: close(), then the same name again - a late done of the old round is not taken """
        cache = QueryCache(self.be.ask, self.be.ask_async, clock=self.clock)
        cache.get('n')
        cache.invalidate('n')                           # ticket 1 on its way
        cache.close()
        self.be.values['n'] = 'v2'
        self.assertEqual(cache.get('n'), 'v2')          # a new round: asked at once
        self.be.deliver(0, value='old round')
        self.assertEqual(cache.get('n'), 'v2')

    def test_cancel_raising_is_logged(self):
        def boom(ticket):
            raise RuntimeError('client closed')
        cache = QueryCache(self.be.ask, self.be.ask_async, boom, clock=self.clock)
        cache.get('n')
        cache.invalidate('n')
        with mock.patch('gui.guiMain.ui_query_cache.log_throttled') as log:
            cache.close()
        log.assert_called_once()

    def test_async_raising_falls_back(self):
        def boom(name, args, done):
            raise RuntimeError('client closed')
        cache = QueryCache(self.be.ask, boom, clock=self.clock)
        cache.get('n')
        with mock.patch('gui.guiMain.ui_query_cache.log_throttled'):
            cache.invalidate('n')
        cache.get('n')
        self.assertEqual(len(self.be.sync), 2)


class AsyncClient:
    """ the S3.4c client side as far as the GUI uses it: query_async, poll, cancel_owner """
    origin = 'local'

    def __init__(self, values):
        self.values, self.tickets, self.due, self.cancelled = dict(values), 0, [], []
        self.queries = []

    def query(self, name, /, **args):
        self.queries.append((name, args))
        return self.values.get(name)

    def query_async(self, name, args=None, done=None, owner=None):
        self.tickets += 1
        self.due.append((owner, done, self.values.get(name)))
        return self.tickets

    def poll(self):
        due, self.due = self.due, []
        for owner, done, value in due:
            if owner not in self.cancelled:
                done(True, '', value)
        return len(due)

    def cancel_owner(self, owner):
        self.cancelled.append(owner)

    def cancel(self, ticket):
        self.cancelled.append(ticket)
        self.due = [d for i, d in enumerate(self.due) if i + 1 != ticket]


class Root:
    def __init__(self, client, col):
        self.ui_client, self.ui_collector = client, col


class TestUiAccessAsync(unittest.TestCase):
    def setUp(self):
        from core.ui_port.client import UiClient
        self.client = AsyncClient({'stats.providers': [{'id': 'p1'}]})
        patcher = mock.patch.object(ui_access, 'client_of', lambda owner: getattr(owner, 'ui_client', None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.UiClient = UiClient
        self.col = SimpleNamespace(poll_client=None, slow_takt=None)
        self.root = Root(self.client, self.col)

    def test_ticket_and_the_collector_polls_the_client(self):
        got = []
        ticket = ui_access.core_query_async(self.root, 'stats.providers', lambda *a: got.append(a))
        self.assertGreater(ticket, 0)
        self.assertIs(self.col.poll_client, self.client)
        self.assertEqual(got, [])                       # never at once
        from gui.guiMain.ui_events_tk import TkUiCollector
        TkUiCollector._poll_async(self.col)
        self.assertEqual(got, [(True, '', [{'id': 'p1'}])])

    def test_without_query_async_zero(self):
        root = Root(SimpleNamespace(query=lambda *a, **k: None), self.col)
        self.assertEqual(ui_access.core_query_async(root, 'stats.providers', lambda *a: None), 0)

    def test_transport_error_is_zero_not_an_exception(self):
        def gone(*a, **k):
            raise ConnectionError('gone')
        self.client.query_async = gone
        with mock.patch.object(ui_access, 'log_throttled') as log:
            self.assertEqual(ui_access.core_query_async(self.root, 'stats.providers', lambda *a: None), 0)
        log.assert_called_once()

    def test_forget_cancels_the_owners_tickets(self):
        got = []
        ui_access.core_query_async(self.root, 'stats.providers', lambda *a: got.append(a))
        ui_access.core_queries_forget(self.root)
        self.assertEqual(self.client.cancelled, [ui_access.owner_key(self.root)])
        from gui.guiMain.ui_events_tk import TkUiCollector
        TkUiCollector._poll_async(self.col)
        self.assertEqual(got, [])

    def test_poll_of_a_gone_client_drops_it(self):
        from gui.guiMain.ui_events_tk import TkUiCollector

        def gone():
            raise EOFError('closed')
        self.col.poll_client = SimpleNamespace(poll=gone)
        with mock.patch('gui.guiMain.ui_events_tk.log_throttled'):
            self.assertEqual(TkUiCollector._poll_async(self.col), 0)
        self.assertIsNone(self.col.poll_client)


class TestFacadeHubKept(unittest.TestCase):
    """ point 3: the statistics model reads providers/describe often - asked once, renewed by stats_ready.
    GUI-2-112: with an owner the FIRST read does not wait either - it goes over query_async (prime) and gives the
    default ([] / None) until the answer came in a collector round """
    def setUp(self):
        from gui.plots.statistic.facade_hub import FacadeHub
        self.client = AsyncClient({'stats.providers': [{'id': 'p1', 'available': True}],
                                   'stats.describe': {'views': []}})
        self.col = SimpleNamespace(poll_client=None, slow_takt=None)
        self.root = Root(self.client, self.col)
        patcher = mock.patch.object(ui_access, 'client_of', lambda owner: getattr(owner, 'ui_client', None))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ui_access, '_collector_of', lambda owner: getattr(owner, 'ui_collector', None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = Clock()
        self.hub = FacadeHub(self.client, clock=self.clock, owner=self.root)

    def answered(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        TkUiCollector._poll_async(self.col)

    def warm(self, hub=None, providers=True, describe=('p1',)):
        """ the first reads (sent, not waited for) and their answers """
        hub = hub or self.hub
        if providers:
            self.assertEqual(hub.providers(), [])
        for pid in describe:
            self.assertIsNone(hub.describe(pid))
        self.answered()

    def test_providers_asked_once(self):
        self.warm()
        for _ in range(32):
            self.assertEqual(self.hub.providers(), [{'id': 'p1', 'available': True}])
            self.hub.describe('p1')
        self.assertEqual(self.client.queries, [])                  # GUI-2-112: no waiting query, also not the first
        self.assertEqual(self.client.tickets, 2)
        self.assertEqual(self.hub.answers(), 2)

    def test_stats_ready_renews_without_waiting(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.warm(describe=())
        self.client.values['stats.providers'] = [{'id': 'p2', 'available': True}]
        self.hub.on_ready('series', 'p1')
        self.assertEqual(self.client.tickets, 1)        # marked only: the event comes after every refresh
        self.assertEqual(self.hub.providers(), [{'id': 'p1', 'available': True}])     # read: sent, not waited for
        self.assertEqual(self.client.tickets, 2)
        TkUiCollector._poll_async(self.col)
        self.assertEqual(self.hub.providers(), [{'id': 'p2', 'available': True}])
        self.assertEqual(len(self.client.queries), 0)   # no waiting query for the event

    def test_stats_ready_touches_only_its_providers_description(self):
        self.warm(providers=False, describe=('p1', 'p2'))
        self.hub.on_ready('series', 'p1')
        self.hub.describe('p2')
        self.assertEqual(self.client.tickets, 2)        # p2 still valid
        self.hub.describe('p1')
        self.assertEqual(self.client.tickets, 3)
        self.assertEqual(self.client.due[0][2], self.client.values['stats.describe'])

    def test_without_owner_kept_but_asked_again_on_the_event(self):
        from gui.plots.statistic.facade_hub import FacadeHub
        hub = FacadeHub(self.client, clock=self.clock)
        hub.providers()
        hub.providers()
        self.assertEqual(len(self.client.queries), 1)
        hub.on_ready('series', 'p1')
        hub.providers()
        self.assertEqual(len(self.client.queries), 2)

    def test_close_keeps_nothing_without_owner(self):
        from gui.plots.statistic.facade_hub import FacadeHub
        hub = FacadeHub(self.client, clock=self.clock)
        hub.providers()
        hub.close()
        hub.providers()
        self.assertEqual(len(self.client.queries), 2)

    def test_next_window_reads_the_shared_answers(self):
        """ R68: a statistics window opened again (same main window, same client) does not wait again """
        from gui.plots.statistic.facade_hub import FacadeHub
        self.warm()
        self.hub.close()
        hub = FacadeHub(self.client, clock=self.clock, owner=self.root)
        self.assertEqual(hub.providers(), [{'id': 'p1', 'available': True}])
        self.assertEqual(hub.describe('p1'), {'views': []})
        self.assertEqual((self.client.queries, self.client.tickets), ([], 2))

    def test_new_client_starts_empty(self):
        from gui.plots.statistic.facade_hub import FacadeHub
        self.warm(describe=())
        other = AsyncClient({'stats.providers': [{'id': 'p9', 'available': True}]})
        self.root.ui_client = other
        hub = FacadeHub(other, clock=self.clock, owner=self.root)
        self.assertEqual(hub.providers(), [])                       # nothing of the old client
        self.answered()
        self.assertEqual(hub.providers(), [{'id': 'p9', 'available': True}])
        self.assertEqual((len(other.queries), other.tickets), (0, 1))


class TestBbsLinkKept(unittest.TestCase):
    """ point 4: bbs.partner_states kept until bbs_changed """
    def setUp(self):
        from gui.bbs_gui.bbs_settings.bbs_link import BbsLink
        self.client = AsyncClient({'bbs.partner_states': {'MD2BBS': {'state': 'idle'}}})
        self.col = SimpleNamespace(poll_client=None, slow_takt=None)
        self.root = Root(self.client, self.col)
        for name, fnc in (('client_of', lambda owner: getattr(owner, 'ui_client', None)),
                          ('_collector_of', lambda owner: getattr(owner, 'ui_collector', None)),
                          ('core_query', lambda owner, name, **args: owner.ui_client.query(name, **args))):
            patcher = mock.patch.object(ui_access, name, fnc)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.link = BbsLink(self.root)

    def test_kept_until_bbs_changed(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.assertEqual(self.link.partner_states(), {})        # PRIO 98 R71: primed, the first read never waits
        TkUiCollector._poll_async(self.col)
        for _ in range(10):
            self.assertEqual(self.link.partner_states(), {'MD2BBS': {'state': 'idle'}})
        self.assertEqual(len(self.client.queries), 0)
        self.client.values['bbs.partner_states'] = {'MD2BBS': {'state': 'connecting'}}
        self.link.on_bbs_changed('status')
        TkUiCollector._poll_async(self.col)
        self.assertEqual(self.link.partner_states(), {'MD2BBS': {'state': 'connecting'}})
        self.assertEqual(len(self.client.queries), 0)

    def test_partner_states_renewed_within_one_tab_refresh(self):
        """ live state without bbs_changed: kept shorter than the tabs' refresh (2 s), renewed without waiting """
        from gui.bbs_gui.bbs_settings.bbs_link import BbsLink
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import REFRESH_MS
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.assertLess(BbsLink.PARTNER_MAX_AGE_S, REFRESH_MS / 1000.0)
        clock = Clock()
        link = BbsLink(self.root)
        link._kept._clock = clock
        link.partner_states()
        TkUiCollector._poll_async(self.col)              # the primed first answer
        self.client.values['bbs.partner_states'] = {'MD2BBS': {'state': 'connecting'}}
        clock.t += REFRESH_MS / 1000.0                  # the next refresh of the tab
        link.partner_states()                           # renews over query_async, shows the last value
        TkUiCollector._poll_async(self.col)
        self.assertEqual(link.partner_states(), {'MD2BBS': {'state': 'connecting'}})
        self.assertEqual(len(self.client.queries), 0)   # PRIO 98 R71: not even the first one waits

    def test_no_answer_is_an_empty_dict(self):
        self.client.values['bbs.partner_states'] = None
        self.assertEqual(self.link.partner_states(), {})

    def test_off_link_asks_nothing(self):
        from gui.bbs_gui.bbs_settings.bbs_link import OffLink
        link = OffLink()
        self.assertEqual(link.partner_states(), {})
        link.on_bbs_changed('status')
        self.assertEqual(link.partner_states(), {})


class TestLocalOnlyOncePerSession(unittest.TestCase):
    """ GUI-2 SOLL to S3.4b: a remote GUI does not ask a local_only name (routing.health_state and its fall-back
    routing.health of the router icon) in every tasker round - refused once, not asked again by this client """
    def setUp(self):
        from core.ui_port.queries import QueryRefused
        self.asked = []

        class NetClient:
            origin = 'net'

            def query(inner, name, /, **args):
                self.asked.append(name)
                raise QueryRefused(f'{name}: {ui_access.LOCAL_ONLY}')

            def snapshot_version(inner, name):
                return 0
        self.client = NetClient()
        self.root = Root(self.client, None)
        patcher = mock.patch.object(ui_access, 'client_of', lambda owner: getattr(owner, 'ui_client', None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_router_icon_asks_once(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        frame = SimpleNamespace(_main_gui=self.root, _router_health=('off',))
        with mock.patch.object(ui_access, 'log_throttled'):
            for _ in range(10):
                health = AlarmIconFrame._router_read(frame)
        self.assertEqual(health['level'], 'off')
        self.assertEqual(sorted(set(self.asked)), ['routing.health', 'routing.health_state'])
        self.assertEqual(len(self.asked), 2)            # one refused round trip each, then none

    def test_other_refusals_are_asked_again(self):
        from core.ui_port.queries import QueryRefused

        def busy(name, /, **args):
            self.asked.append(name)
            raise QueryRefused(f'{name}: too many open queries')
        self.client.query = busy
        with mock.patch.object(ui_access, 'log_throttled'):
            ui_access.core_query(self.root, 'channel')
            ui_access.core_query(self.root, 'channel')
        self.assertEqual(self.asked, ['channel', 'channel'])

    def test_a_new_client_asks_again(self):
        with mock.patch.object(ui_access, 'log_throttled'):
            ui_access.core_query(self.root, 'routing.health')
            self.root.ui_client = type(self.client)()
            ui_access.core_query(self.root, 'routing.health')
        self.assertEqual(self.asked, ['routing.health', 'routing.health'])


class TestTransportText(unittest.TestCase):
    """ GUI-2 NIT 1: an OSError of a local client is no lost connection - its text says so """
    def _refusal(self, origin):
        from core.ui_port.commands import CommandRefused

        class Client:
            def query(inner, name):
                raise OSError('disk full')
        Client.origin = origin
        with self.assertRaises(CommandRefused) as cm:
            ui_access.transport(Client().query, 'x.y', 'x.y')
        return str(cm.exception)

    def test_net_client_no_connection(self):
        self.assertIn(ui_access.NO_CONNECTION, self._refusal('net'))

    def test_local_client_keeps_its_text(self):
        text = self._refusal('local')
        self.assertNotIn(ui_access.NO_CONNECTION, text)
        self.assertIn('disk full', text)


class TestEventsReachTheWindows(unittest.TestCase):
    def test_bbs_changed_and_stats_ready_go_to_the_windows(self):
        from gui.guiMain import ui_events_tk
        heard = []
        win = SimpleNamespace(bbs_changed=lambda what: heard.append(('bbs', what)),
                              stats_ready=lambda kind, provider: heard.append(('stats', kind, provider)))
        col = SimpleNamespace(_gui=SimpleNamespace(main_win=object()))
        col._to_windows = lambda m, *a: ui_events_tk.TkUiCollector._to_windows(col, m, *a)
        with mock.patch.object(ui_events_tk, 'open_toplevels', lambda root: [win, SimpleNamespace()]):
            ui_events_tk.TkUiCollector._ev_bbs_changed(col, {'what': 'status'})
            ui_events_tk.TkUiCollector._ev_stats_ready(col, {'kind': 'series', 'provider': 'p1'})
        self.assertEqual(heard, [('bbs', 'status'), ('stats', 'series', 'p1')])

    def test_the_two_windows_have_the_method(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        from gui.guiMain.ui_events_tk import BBS_CHANGED_METHOD, STATS_READY_METHOD
        from gui.plots.statistic.window import StatWindow
        self.assertTrue(callable(getattr(BBSSettingsMain, BBS_CHANGED_METHOD, None)))
        self.assertTrue(callable(getattr(StatWindow, STATS_READY_METHOD, None)))


if __name__ == '__main__':
    unittest.main()
