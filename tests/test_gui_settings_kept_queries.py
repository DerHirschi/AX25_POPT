import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, KOORDINATION): the state queries the settings pages read in every refresh round and at every
open (core_link.KEPT: notify.status, mcast.state) are kept per main window - one wait for the first
read, the later reads get a copy of the kept answer; renew() asks again over query_async, fresh() forgets (a change
of the page's own); a new client starts empty. Other queries are asked each time as before. converse.state: its
page shows it every 2 s - the round asks it over query_async and shows the answer when it came."""
import unittest
from unittest import mock

from gui.guiMain import ui_access
from gui.settings import core_link


class Main:
    def __init__(self):
        self.ui_client = object()


class _Core(unittest.TestCase):
    def setUp(self):
        self.main = Main()
        self.waited, self.sent, self.cancelled = [], [], []
        self.answer = {'host': {'ok': True}, 'links': [1, 2]}

        def query(owner, name, /, **args):
            if getattr(owner, 'ui_client', None) is None:
                return None                                     # as ui_access.core_query without a client
            self.waited.append((name, args))
            return dict(self.answer)

        def query_async(owner, name, done, /, **args):
            self.sent.append((name, args, done))
            return len(self.sent)
        for target, fnc in (('client_of', lambda owner: getattr(owner, 'ui_client', None)),
                            ('core_query', query), ('core_query_async', query_async),
                            ('core_query_cancel', lambda owner, ticket: self.cancelled.append(ticket))):
            patcher = mock.patch.object(ui_access, target, fnc)
            patcher.start()
            self.addCleanup(patcher.stop)


class TestKeptQueries(_Core):
    def test_one_wait_then_kept_copies(self):
        first = core_link.query(self.main, 'notify.status')
        first['links'].append(3)                              # the reader changes its copy
        second = core_link.query(self.main, 'notify.status')
        self.assertEqual(second['links'], [1, 2])
        self.assertEqual(len(self.waited), 1)

    def test_other_queries_each_time(self):
        core_link.query(self.main, 'beacon.files')
        core_link.query(self.main, 'beacon.files')
        self.assertEqual(len(self.waited), 2)

    def test_args_kept_apart(self):
        core_link.query(self.main, 'mcast.state', member_call='')
        core_link.query(self.main, 'mcast.state', member_call='MD2ABC')
        core_link.query(self.main, 'mcast.state', member_call='MD2ABC')
        self.assertEqual(len(self.waited), 2)

    def test_renew_without_waiting(self):
        core_link.query(self.main, 'notify.status')
        self.assertEqual(core_link.renew(self.main, 'notify.status'), 1)
        self.assertEqual([n for n, _a, _d in self.sent], ['notify.status'])
        self.sent[0][2](True, '', {'hub': True, 'n': 2})
        self.assertEqual(core_link.query(self.main, 'notify.status'), {'hub': True, 'n': 2})
        self.assertEqual(len(self.waited), 1)

    def test_fresh_asks_at_once(self):
        core_link.query(self.main, 'mcast.state', member_call='')
        self.answer = {'cfgs': {'mcast_default_ch': 4}}
        self.assertEqual(core_link.fresh(self.main, 'mcast.state'), 1)
        self.assertEqual(core_link.query(self.main, 'mcast.state', member_call=''), self.answer)
        self.assertEqual(len(self.waited), 2)

    def test_new_client_starts_empty(self):
        core_link.query(self.main, 'notify.status')
        self.main.ui_client = object()
        core_link.query(self.main, 'notify.status')
        self.assertEqual(len(self.waited), 2)

    def test_without_client_nothing(self):
        self.main.ui_client = None
        self.assertIsNone(core_link.query(self.main, 'notify.status'))
        self.assertEqual(core_link.renew(self.main, 'notify.status'), 0)

    def test_mcast_change_reads_fresh(self):
        from gui.settings.mcast_link import McastLink
        link = McastLink(self.main)
        self.answer = {'cfgs': {'mcast_default_ch': 1}}
        self.assertEqual(link.get_default_channel(), 1)
        called = []
        with mock.patch.object(core_link, 'call_then',
                               side_effect=lambda win, name, done, **a: (done(True, ''), 5)[1]):
            self.answer = {'cfgs': {'mcast_default_ch': 2}}
            link.change('mcast.del_channel', lambda ok, err: called.append(link.get_default_channel()), ch=1)
        self.assertEqual(called, [2])                           # the done of the change sees the new state



class TestConverseRound(_Core):
    def tab(self):
        from gui.settings.guiConverseSettings import ConverseSettings
        tab = ConverseSettings.__new__(ConverseSettings)
        tab._settings_win, tab._closed, tab._after_id, tab._conv_state = self.main, False, None, None
        tab.winfo_exists = lambda: True
        tab.after = lambda ms, fn: ('after', ms, fn)
        self.shown = []
        tab._show_round = lambda read=True: self.shown.append((read, tab._conv_state))
        tab._refresh = lambda: self.shown.append('read at once')
        return tab

    def test_not_kept(self):
        self.assertNotIn('converse.state', core_link.KEPT)

    def test_round_without_waiting(self):
        from core.ui_port.plain import freeze
        tab = self.tab()
        tab._tick()
        self.assertEqual(([n for n, _a, _d in self.sent], self.waited, self.shown), (['converse.state'], [], []))
        self.sent[0][2](True, '', freeze({'host': {'state': 'up'}}))
        self.assertEqual(self.shown, [(False, {'host': {'state': 'up'}})])
        self.assertEqual(tab._after_id[:2], ('after', 2000))      # the next round planned after the answer

    def test_answer_after_close_plans_nothing(self):
        tab = self.tab()
        tab._tick()
        tab._closed = True
        self.sent[0][2](True, '', {'host': {}})
        self.assertEqual((self.shown, tab._after_id), ([], None))

    def test_without_client_read_at_once(self):
        self.main.ui_client = None
        tab = self.tab()
        tab._tick()
        self.assertEqual((self.sent, self.shown), ([], ['read at once']))


if __name__ == '__main__':
    unittest.main()
