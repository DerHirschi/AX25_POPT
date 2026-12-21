""" Core interfaces of the converse window (CONVERSE>KOORDINATION-56): partner history, hold and
reconnect of one partner, loop counter, protocol trace subscription. """
import unittest

from converse import permlinks as pl
from tests import test_converse_links as tl
from tests.test_converse_links import Clock, link_cfg
# tl.TestTransport is not imported by name: its tests would run here a second time


class TestPermLinkHistory(unittest.TestCase):

    def setUp(self):
        self.clock = Clock()
        self.p = pl.PermLinks(self.clock)
        self.p.configure([link_cfg('md2nod', 'MD2NOD')])

    def events(self, p):
        return [e for _t, e, _r in p.history]

    def test_state_changes_are_noted(self):
        p = self.p.due()[0]
        self.p.connecting(p, 'h')
        self.p.failed(p, 'no link')
        self.clock.t += 200
        self.p.due()
        self.p.connecting(p, 'h')
        self.p.up(p, 'h')
        self.p.down(p, pl.LOOP_REASON)
        self.assertEqual(self.events(p), ['connecting', 'failed', 'connecting', 'up', 'down'])
        self.assertEqual(p.history[1][2], 'no link')
        self.assertEqual(p.history[-1], (self.clock.t, 'down', 'loop detect'))

    def test_history_is_bounded(self):
        p = self.p.get('md2nod')
        for _ in range(pl.HISTORY_MAX + 20):
            self.p.connecting(p, 'h')
        self.assertEqual(len(p.history), pl.HISTORY_MAX)

    def test_changed_partner_keeps_its_history(self):
        p = self.p.due()[0]
        self.p.connecting(p, 'h')
        self.p.configure([link_cfg('md2nod', 'MD2NOD', port_id=3)])
        q = self.p.get('md2nod')
        self.assertIsNot(q, p)
        self.assertEqual(self.events(q), ['connecting', 'changed'])

    def test_held_is_not_dialed_until_released(self):
        p = self.p.get('md2nod')
        self.p.hold(p)
        self.clock.t += 5 * 3600
        self.assertEqual(self.p.due(), [])
        self.p.release(p)
        self.assertEqual(self.p.due(), [p])
        self.assertEqual(self.events(p), ['held', 'released'])

    def test_release_lifts_the_loop_lock(self):
        p = self.p.due()[0]
        self.p.up(p, 'h')
        self.p.down(p, pl.LOOP_REASON)
        self.assertEqual(self.p.due(), [])
        self.p.release(p)
        self.assertFalse(p.locked)
        self.assertEqual(self.p.due(), [p])

    def test_restart_releases_held_partners(self):
        p = self.p.get('md2nod')
        self.p.hold(p)
        self.p.unlock_all()
        self.assertFalse(p.held)
        self.assertEqual(self.p.due(), [p])


class TestHoldAndReconnect(unittest.TestCase):
    """ A = md1nod dials B = md2nod (B: 'accept'), set up like TestTransport """
    setUp = tl.TestTransport.setUp
    tick = tl.TestTransport.tick
    connect = tl.TestTransport.connect

    def row(self, lc, name):
        return next(r for r in lc.link_rows() if r['name'] == name)

    def test_disconnect_holds_the_partner(self):
        self.connect()
        self.assertEqual(self.A.lc.disconnect_link('md2nod'), (True, 'held'))
        self.wire.pump()
        self.assertEqual(self.A.lc.engine.link_items(), [])
        self.assertEqual(self.B.lc.engine.link_items(), [])
        self.tick(3 * 3600)
        self.assertEqual(len(self.A.dialed), 1)                 # never dialed again
        row = self.row(self.A.lc, 'md2nod')
        self.assertEqual((row['state'], row['enabled']), ('held', True))
        self.assertEqual(self.A.lc.host_status()['state'], 'none')     # on purpose: not an error
        conds = {c['key']: c for c in self.A.lc.conditions()}
        self.assertEqual(list(conds), ['held:md2nod'])
        self.assertEqual((conds['held:md2nod']['severity'], conds['held:md2nod']['title_key']),
                         ('info', 'cv_cond_held'))
        events = [h['event'] for h in self.A.lc.link_history('md2nod')]
        self.assertEqual(events, ['connecting', 'up', 'held', 'down'])
        self.assertEqual(self.A.lc.link_history('md2nod')[-1]['reason'], 'held')

    def test_reconnect_dials_at_once(self):
        self.connect()
        self.A.lc.disconnect_link('md2nod')
        self.tick(100)
        self.assertEqual(self.A.lc.reconnect_link('md2nod'), (True, 'reconnect'))
        self.connect()
        self.assertEqual(len(self.A.dialed), 2)
        self.assertEqual(self.row(self.A.lc, 'md2nod')['state'], 'up')
        self.assertEqual(self.A.lc.conditions(), [])

    def test_reconnect_of_a_link_that_is_up(self):
        self.connect()
        first = self.A.lc._permlinks.get('md2nod').handle
        self.assertEqual(self.A.lc.reconnect_link('md2nod'), (True, 'reconnect'))
        self.wire.pump()
        self.assertEqual(first.l3_state_id, 0)
        self.tick(10)
        self.connect()
        self.assertEqual(len(self.A.dialed), 2)
        self.assertEqual(self.row(self.A.lc, 'md2nod')['state'], 'up')

    def test_held_accept_partner_is_refused_not_a_user(self):
        self.B.lc.disconnect_link('md1nod')
        self.connect()
        self.assertEqual(self.B.lc.engine.link_items(), [])
        self.assertEqual(self.B.lc.engine.user_count(), 0)
        self.assertEqual(self.row(self.B.lc, 'md1nod')['state'], 'held')
        self.assertEqual(self.B.lc.reconnect_link('md1nod'), (True, 'accepting'))
        self.tick(400)
        self.connect()
        self.assertEqual(self.row(self.B.lc, 'md1nod')['state'], 'up')

    def test_restart_releases(self):
        self.connect()
        self.A.lc.disconnect_link('md2nod')
        self.wire.pump()
        self.A.lc.restart_links()
        self.connect()
        self.assertEqual(self.row(self.A.lc, 'md2nod')['state'], 'up')

    def test_unknown_or_switched_off_partner(self):
        self.assertEqual(self.A.lc.disconnect_link('md9zzz'), (False, 'no such partner'))
        self.assertEqual(self.A.lc.reconnect_link('md9zzz'), (False, 'no such partner'))
        self.assertEqual(self.A.lc.link_history('md9zzz'), [])
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', port_id=1, enabled=False)])
        self.assertEqual(self.A.lc.reconnect_link('md2nod'), (False, 'partner off'))

    def test_loops_are_counted(self):
        self.connect()
        out = self.A.lc._permlinks.get('md2nod').handle
        self.assertEqual(self.A.lc.engine.stats['loops'], 0)
        self.A.lc.engine.link_input(out, b'/\xff\x80DEST md1nod 5')     # our own name: loop
        self.wire.pump()
        self.assertEqual(self.A.lc.engine.snapshot()['stats']['loops'], 1)


class TestTraceSubscription(unittest.TestCase):
    setUp = tl.TestTransport.setUp
    tick = tl.TestTransport.tick
    connect = tl.TestTransport.connect

    def test_subscriber_gets_the_protocol_with_the_switch_off(self):
        got = []
        self.A.lc.engine.trace_subscribe(lambda *entry: got.append(entry))
        self.assertFalse(self.A.lc.engine.limits.get('trace'))
        self.connect()
        self.assertTrue(got)
        when, direction, name, line = got[0]
        self.assertEqual((direction, name), ('TX', 'md2nod'))
        self.assertLessEqual(when, self.clock.t)
        self.assertTrue(line.startswith('/..HOST md1nod '))
        self.assertIn('RX', {d for _t, d, _n, _l in got})

    def test_channel_trace_unchanged_and_no_readers_without_switch(self):
        sent = []
        self.A.lc.engine.login('ua', 'MD1AAA', sent.append, channel=32767)
        self.connect()
        self.assertNotIn(b'/..HOST', b''.join(sent))

    def test_unsubscribe_and_faulty_subscriber(self):
        got = []

        def bad(*_entry):
            raise RuntimeError('window gone')

        def good(*entry):
            got.append(entry)
        self.A.lc.engine.trace_subscribe(bad)
        self.A.lc.engine.trace_subscribe(good)
        with self.assertLogs(level='WARNING'):
            self.connect()
        self.assertEqual(self.row_state(), 'up')            # a failing subscriber breaks nothing
        n = len(got)
        self.A.lc.engine.trace_unsubscribe(bad)
        self.A.lc.engine.trace_unsubscribe(good)
        self.tick(120)                                      # PING/PONG
        self.assertEqual(len(got), n)
        self.assertEqual(self.A.lc.engine._trace_out, [])

    def row_state(self):
        return self.A.lc.link_rows()[0]['state']


if __name__ == '__main__':
    unittest.main()
