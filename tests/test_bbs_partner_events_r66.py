"""KOORDINATION>BBS-150 (finding of DEV-GUI): the forward loop changed bbs.partner_states without an event, the GUI had
to poll every 1.5 s. Now the BBS cron sends bbs_changed(what='partners') on a real change of a partner (state, mode,
windows, waiting for a window; a partner added or removed), at most once per partner and second, nothing for times
and counters that move every round. Also through the real UiEvents. Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.bbs_main import BBS


def st(state='waiting', mode='', next_try=None, queued_pn=0, window=None, window_wait=None, last_err=''):
    return dict(state=state, mode=mode, next_try=next_try, last_ok=None, last_err=last_err, queued_pn=queued_pn,
                queued_bl=0, window=window or {'conn_window': None}, window_wait=window_wait)


class Env(unittest.TestCase):
    def setUp(self):
        self.box = BBS.__new__(BBS)
        self.events = mock.Mock()
        self.box._port_handler = SimpleNamespace(ui_events=self.events)
        self.states = {'MD2BBS': st(), 'MD3BBS': st()}
        self.box.get_partner_states = lambda: {k: dict(v) for k, v in self.states.items()}
        self.now = 1000.0
        p = mock.patch('bbs.bbs_main.time.monotonic', lambda: self.now)
        p.start()
        self.addCleanup(p.stop)

    def tick(self, dt=2.0) -> int:
        self.now += dt
        self.events.publish.reset_mock()
        self.box._partner_events_task()
        for call in self.events.publish.call_args_list:
            self.assertEqual(call.args, ('bbs_changed',))
            self.assertEqual(call.kwargs, {'what': 'partners'})
        return self.events.publish.call_count


class TestPartnerEvents(Env):
    def test_first_round_is_the_baseline(self):
        self.assertEqual(self.tick(), 0)
        self.assertEqual(self.tick(), 0)

    def test_real_changes_only(self):
        self.tick()
        self.states['MD2BBS'] = st(next_try=1234, queued_pn=7)        # times and counters: no event
        self.assertEqual(self.tick(), 0)
        self.states['MD2BBS'] = st('connected', mode='FBB')            # connecting: one event
        self.assertEqual(self.tick(), 1)
        self.assertEqual(self.tick(), 0)                               # the same again: none
        self.states['MD2BBS'] = st('connected', mode='FBB', window={'conn_window': 1767000000})
        self.assertEqual(self.tick(), 1)                               # its window closed
        self.states['MD3BBS'] = st(window_wait=99.0)
        self.assertEqual(self.tick(), 1)                               # waits for the window
        self.states['MD4BBS'] = st()
        self.assertEqual(self.tick(), 1)                               # a new partner
        del self.states['MD3BBS']
        self.assertEqual(self.tick(), 1)                               # a partner removed
        self.assertEqual(self.tick(), 0)

    def test_once_per_partner_and_second(self):
        self.tick()
        self.states['MD2BBS'] = st('connected')
        self.assertEqual(self.tick(0.3), 1)
        self.states['MD2BBS'] = st('waiting')
        self.assertEqual(self.tick(0.3), 0)                            # 0.3 s after the last one: later
        self.assertEqual(self.tick(0.8), 1)                            # the change is not lost
        self.assertEqual(self.tick(0.3), 0)
        self.states['MD3BBS'] = st('error')
        self.assertEqual(self.tick(0.1), 1)                            # another partner: its own second

    def test_error_reason(self):
        # KOORDINATION 26.12.: a new reason is a change; numbers and times in it are not
        self.tick()
        self.states['MD2BBS'] = st('error', last_err='no answer after 30 s, try 2')
        self.assertEqual(self.tick(), 1)
        self.states['MD2BBS'] = st('error', last_err='no answer after 45 s,  try 3')
        self.assertEqual(self.tick(), 0)
        self.states['MD2BBS'] = st('error', last_err='password wrong')
        self.assertEqual(self.tick(), 1)
        long = 'password wrong at the partner, ' * 4
        self.states['MD2BBS'] = st('error', last_err=long)
        self.assertEqual(self.tick(), 1)
        self.states['MD2BBS'] = st('error', last_err=long + 'x' * 500)
        self.assertEqual(self.tick(), 0)                               # cut: a long tail is no change

    def test_gone_and_back_within_a_second(self):
        self.tick()
        del self.states['MD3BBS']
        self.assertEqual(self.tick(), 1)
        self.states['MD3BBS'] = st()
        self.assertEqual(self.tick(0.3), 0)                            # the stamp stays: later
        self.assertEqual(self.tick(0.8), 1)                            # back: told after the second, not lost

    def test_stamps_of_removed_partners_cleaned(self):
        self.tick()
        for i in range(5, 9):
            self.states[f'MD{i}BBS'] = st()
        self.tick()
        for i in range(5, 9):
            del self.states[f'MD{i}BBS']
        self.tick()
        self.assertEqual(len(self.box._partner_event_ts), 4)
        self.tick(BBS.PARTNER_STAMP_KEEP_S)
        self.assertEqual(self.box._partner_event_ts, {})

    def test_several_partners_one_event(self):
        self.tick()
        self.states = {'MD2BBS': st('connected'), 'MD3BBS': st('error')}
        self.assertEqual(self.tick(), 1)                               # coalesced by 'what' anyway

    def test_no_events_object(self):
        self.box._port_handler = SimpleNamespace()
        self.box._partner_events_task()                                # nothing to send to, no error


class TestRealEvents(Env):
    def test_a_subscriber_gets_it(self):
        from core.ui_port.events import UiEvents
        events = UiEvents()
        self.box._port_handler = SimpleNamespace(ui_events=events)
        got = []
        sub = events.subscribe(lambda kind, f: got.append((kind, f)), name='t', kinds=('bbs_changed',),
                               role='operator', origin='local')
        self.box._partner_events_task()
        self.states['MD2BBS'] = st('connected')
        self.now += 2
        self.box._partner_events_task()
        sub.drain()
        self.assertEqual([k for k, _f in got], ['bbs_changed'])
        self.assertEqual(got[0][1].get('what'), 'partners')


if __name__ == '__main__':
    unittest.main()
