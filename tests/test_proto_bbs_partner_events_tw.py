"""
BBS-150 (KOORDINATION, bbs/bbs_main.py 3a0f83d12): bbs_changed(what='partners') when a forward partner really
changes. Independent tests of DEV-Testwache from the order, not from the code:
  - at most one bbs_changed(partners) per partner and second;
  - a change is never lost (a throttled one goes out later);
  - times and counters (next_try, last_ok, queued_pn, queued_bl, the epoch of a window opening) trigger nothing;
  - real changes: state, mode, which windows are closed, waiting for a window; a partner added or removed.
A BBS without __init__, get_partner_states faked, a fake clock (time.monotonic), the events recorded. Calls MD<n>xxx.
"""
import unittest
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS


def st(state='waiting', mode='', next_try=100, last_ok=None, last_err='', q_pn=0, q_bl=0, window=None,
       window_wait=None):
    return dict(state=state, mode=mode, next_try=next_try, last_ok=last_ok, last_err=last_err, queued_pn=q_pn,
                queued_bl=q_bl, window=dict(window or {'conn_window': None, 'pn_window': None, 'bl_window': None}),
                window_wait=window_wait)


class Base(unittest.TestCase):
    def setUp(self):
        self.t = 1000.0
        p = mock.patch.object(bbs_main.time, 'monotonic', lambda: self.t)
        p.start()
        self.addCleanup(p.stop)
        self.events = []
        self.bbs = BBS.__new__(BBS)
        self.bbs._port_handler = mock.Mock()
        self.bbs._port_handler.ui_events.publish = lambda kind, **f: self.events.append((self.t, kind, f))
        self.states = {'MD1AAA': st(), 'MD2BBB': st()}
        self.bbs.get_partner_states = lambda: {c: dict(s) for c, s in self.states.items()}
        self.round()                                     # the first round: baseline only

    def round(self, dt=2.0):
        self.bbs._partner_events_task()
        n = len(self.events)
        self.t += dt
        return n

    def partner_events(self):
        return [e for e in self.events if e[1] == 'bbs_changed' and e[2].get('what') == 'partners']


class Baseline(Base):
    def test_first_round_no_event(self):
        self.assertEqual(self.events, [])

    def test_no_ui_events_no_error(self):
        bbs = BBS.__new__(BBS)
        bbs._port_handler = object()
        bbs.get_partner_states = lambda: {'MD1AAA': st()}
        bbs._partner_events_task()


class TimesAndCounters(Base):
    def test_times_counters_window_epochs_trigger_nothing(self):
        for i in range(1, 6):
            self.states['MD1AAA'] = st(next_try=100 + i * 30, last_ok=50 + i, q_pn=i, q_bl=2 * i,
                                       window={'conn_window': None, 'pn_window': None, 'bl_window': None})
            self.round()
        self.assertEqual(self.partner_events(), [])

    def test_closed_window_epoch_moves_no_event(self):
        self.states['MD1AAA'] = st(window={'conn_window': 5000, 'pn_window': None, 'bl_window': None})
        self.round()
        n = len(self.partner_events())
        self.assertEqual(n, 1, 'closing a window is a real change')
        for epoch in (5100, 5200):
            self.states['MD1AAA'] = st(window={'conn_window': epoch, 'pn_window': None, 'bl_window': None})
            self.round()
        self.assertEqual(len(self.partner_events()), n, 'only the next opening time moved')

    def test_window_wait_start_is_a_change_its_time_not(self):
        self.states['MD1AAA'] = st(window_wait=10)
        self.round()
        self.assertEqual(len(self.partner_events()), 1)
        self.states['MD1AAA'] = st(window_wait=99)
        self.round()
        self.assertEqual(len(self.partner_events()), 1)
        self.states['MD1AAA'] = st()
        self.round()
        self.assertEqual(len(self.partner_events()), 2, 'no longer waiting')


class RealChanges(Base):
    def test_state_mode_added_removed(self):
        steps = (('state', lambda: self.states.__setitem__('MD1AAA', st(state='connected'))),
                 ('mode', lambda: self.states.__setitem__('MD1AAA', st(state='connected', mode='B2F'))),
                 ('added', lambda: self.states.__setitem__('MD3CCC', st())),
                 ('removed', lambda: self.states.pop('MD2BBB')))
        for i, (what, change) in enumerate(steps, 1):
            with self.subTest(what=what):
                change()
                self.round()
                self.assertEqual(len(self.partner_events()), i)

    def test_one_event_for_several_partners_in_one_round(self):
        self.states['MD1AAA'] = st(state='connected')
        self.states['MD2BBB'] = st(state='error')
        self.round()
        self.assertEqual(len(self.partner_events()), 1)


class Throttle(Base):
    def test_at_most_once_per_partner_and_second_not_lost(self):
        self.states['MD1AAA'] = st(state='connected')
        self.round(dt=0.3)
        self.states['MD1AAA'] = st(state='error')
        self.round(dt=0.3)                               # 0.3 s later: throttled
        self.assertEqual(len(self.partner_events()), 1)
        self.round(dt=0.5)                               # 0.6 s: still within the second
        self.assertEqual(len(self.partner_events()), 1)
        self.round(dt=2.0)                               # 1.1 s: the throttled change goes out
        self.assertEqual(len(self.partner_events()), 2, 'a change is never lost')
        self.round()
        self.assertEqual(len(self.partner_events()), 2, 'and only once')
        times = [e[0] for e in self.partner_events()]
        self.assertGreaterEqual(times[1] - times[0], 1.0)

    def test_change_back_within_the_second_still_ends_right(self):
        """ A -> B (event) -> A within the second: the GUI saw B, the partner is A again: it must learn it """
        self.states['MD1AAA'] = st(state='connected')
        self.round(dt=0.4)
        self.states['MD1AAA'] = st()                     # back to 'waiting'
        self.round(dt=0.4)
        self.round(dt=2.0)                               # still within the second of the first event
        self.round()
        self.assertEqual(len(self.partner_events()), 2)

    def test_one_partner_throttled_does_not_hold_another(self):
        self.states['MD1AAA'] = st(state='connected')
        self.round(dt=0.2)
        self.states['MD1AAA'] = st(state='error')       # throttled
        self.states['MD2BBB'] = st(state='connected')   # its own second: goes out now
        self.round(dt=0.2)
        self.assertEqual(len(self.partner_events()), 2)
        self.round(dt=2.0)                               # 0.4 s after MD1AAA's event: still throttled
        self.round()
        self.assertEqual(len(self.partner_events()), 3, "MD1AAA's change later")

    def test_removed_and_back_within_the_second(self):
        self.states.pop('MD2BBB')
        self.round(dt=0.2)
        self.states['MD2BBB'] = st()
        self.round(dt=0.2)
        self.round(dt=2.0)
        self.round()
        self.assertEqual(len(self.partner_events()), 2, 'gone and back: both seen')


class ThrottleRemoved(Base):
    def test_removed_and_back_at_most_once_per_second(self):
        """ the order: at most once per partner and second - also when the partner goes and comes back """
        self.states.pop('MD2BBB')
        self.round(dt=0.2)
        self.states['MD2BBB'] = st()
        self.round(dt=0.2)
        times = [e[0] for e in self.partner_events()]
        self.assertEqual(len(times), 1, 'two events for MD2BBB within 0.2 s: %r' % (times,))


class Question(Base):
    @unittest.skip('question to KOORDINATION: is a new error reason (last_err, state stays error) a real change?')
    def test_new_error_reason_same_state(self):
        self.states['MD1AAA'] = st(state='error', last_err='link down')
        self.round()
        self.states['MD1AAA'] = st(state='error', last_err='password wrong')
        self.round()
        self.assertEqual(len(self.partner_events()), 2)


if __name__ == '__main__':
    unittest.main()
