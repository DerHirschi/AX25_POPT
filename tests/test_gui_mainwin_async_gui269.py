import cli  # noqa: F401  (import order: avoids circular imports)
""" GUI-269 (3) (KOORDINATION, PRIO 176 measurement): in the remote GUI the main window stood one round trip per
question (>= 200 ms over a slow line) - channel_detail at every status change of the channel (ConnStatusBar.
update_station_info) and routing.health every second before the snapshot routing.health_state is built
(AlarmIconFrame._router_read). Both ask without waiting now; the answer shows in a later round; one question on its
way at most; no answer: asked again (status bar after INFO_RETRY_MS, router after ROUTER_RETRY_S), the shown
values stay. Real LocalClient and collector (tests/round_world); the windows by __new__ with stand-ins, Tk-free.
Counter-check: on the base every call waited (world.waited). Calls MD<n>xxx. """
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames import guiMain_AlarmFrame as af
from gui.guiMain.frames import guiMain_ConnStatusFrame as cs
from round_world import RoundWorld

DETAIL = {'to_call': 'MD2ABC', 'userdb': None, 'link': False, 'pipe': False, 'ft_dir': None, 'call_unproven': False}


class TestStatusBar(unittest.TestCase):
    def setUp(self):
        self.detail = dict(DETAIL)
        self.world = RoundWorld(self, {'channel_detail': (lambda core, ch_id: dict(self.detail, ch=ch_id),
                                                                  {'ch_id': int})})
        self.world.main.channel_index = 1
        bar = cs.ConnStatusBar.__new__(cs.ConnStatusBar)
        bar._gui_root = self.world.main
        bar.shown, bar.later = [], []
        bar._show_station_info = bar.shown.append
        bar.after = lambda ms, fn: bar.later.append((ms, fn))
        self.bar = bar

    def test_no_wait_and_the_answer_shows(self):
        self.bar.update_station_info()
        self.assertEqual(self.bar.shown, [])                    # nothing shown before the answer
        self.assertTrue(self.world.settle())
        self.assertEqual([d['ch'] for d in self.bar.shown], [1])
        self.assertEqual(self.world.waited, [])
        self.assertEqual(self.world.sent, ['channel_detail'])

    def test_one_on_its_way_a_change_meanwhile_asks_again(self):
        self.bar.update_station_info()
        self.world.main.channel_index = 2
        self.bar.update_station_info()                          # one on its way: noted, not sent
        self.assertEqual(self.world.sent, ['channel_detail'])
        self.assertTrue(self.world.settle())
        self.assertTrue(self.world.settle())
        self.assertEqual([d['ch'] for d in self.bar.shown], [2])   # the old answer is not shown
        self.assertEqual(self.world.sent, ['channel_detail'] * 2)
        self.assertEqual(self.world.waited, [])

    def test_no_answer_asked_again_and_kept_for_the_click(self):
        with mock.patch.object(cs, 'core_query_async',
                               lambda owner, name, done, **args: done(False, 'timeout', None) or 7):
            self.bar.update_station_info()
        self.assertEqual(self.bar.shown, [])                    # kept as shown
        self.assertEqual([ms for ms, _fn in self.bar.later], [cs.INFO_RETRY_MS])
        self.bar.later[0][1]()                                  # the retry: asked again, now answered
        self.assertTrue(self.world.settle())
        self.assertEqual(len(self.bar.shown), 1)
        self.assertEqual(self.bar._station_with_entry()[0]['to_call'], 'MD2ABC')     # the kept row, no round trip
        self.assertEqual(self.world.waited, [])

    def test_without_channel_no_question(self):
        self.world.main.channel_index = 0
        self.bar.update_station_info()
        self.assertEqual((self.bar.shown, self.world.sent), ([None], []))


class TestRouterIcon(unittest.TestCase):
    def setUp(self):
        self.health = {'present': True, 'enabled': True, 'level': 'ok', 'links_up': 2, 'links_total': 2,
                       'problem': None}
        self.world = RoundWorld(self, {'routing.health': lambda core: dict(self.health)})
        self.frame = SimpleNamespace(_main_gui=self.world.main, _router_health=None)
        patch = mock.patch.object(af, 'snapshot', return_value=None)     # the snapshot not built yet
        patch.start()
        self.addCleanup(patch.stop)

    def read(self):
        return af.AlarmIconFrame._router_read(self.frame)

    def test_never_waits_one_on_its_way(self):
        for _ in range(5):
            self.assertEqual(self.read()['level'], 'off')       # as shown until the answer came
        self.assertEqual(self.world.sent, ['routing.health'])
        self.assertTrue(self.world.settle())
        self.assertEqual(self.read()['level'], 'ok')
        self.assertEqual(self.world.waited, [])

    def test_no_answer_asked_again_later(self):
        clock = [100.0]
        fail = mock.patch.object(af, 'core_query_async', lambda owner, name, done, **a: done(False, 'x', None) or 3)
        with fail, mock.patch.object(af.time, 'monotonic', lambda: clock[0]):
            self.read()
            self.read()                                         # waits ROUTER_RETRY_S
            self.assertEqual(self.world.sent, [])
            clock[0] += af.ROUTER_RETRY_S + 0.1
        with mock.patch.object(af.time, 'monotonic', lambda: clock[0]):
            self.read()
        self.assertEqual(self.world.sent, ['routing.health'])
        self.assertTrue(self.world.settle())
        self.assertEqual(self.read()['level'], 'ok')
        self.assertEqual(self.world.waited, [])


if __name__ == '__main__':
    unittest.main()
