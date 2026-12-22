"""B1 (dead neighbour): connect tries of a routing link that never answers. TNN calls such a
neighbour about 93 SABM per hour (anonymised capture). PoPT: at most link_sabm SABM per try (the
AX.25 side asks engine.link_max_sabm), link_tries_fast tries with the short pause, then the pause
keeps doubling up to link_pause_max. A frame of the neighbour or the sysop ends the pause.
Calls are free inventions (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing import link_manager as LM
from core.routing.constants import DEFAULT_PARAMS, PARAM_LIMITS
from tests.test_routing_sim import make_engine, WIRE, ENGINES

NBR = 'MD2NBR'


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class TestRetryPause(unittest.TestCase):
    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.e = make_engine('MD1NOD', 'NODE', [])
        routing = dict(links=[dict(call=NBR, typ='I', port_id=0, enabled=True)])
        self.e.db.set_peers(self.e.links.build_peers(routing))
        self.e.refresh_claim_map()
        self.peer = self.e.db.find_peer(NBR, 0)
        self.clock = Clock()
        patcher = mock.patch.object(LM.time, 'time', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_defaults_and_limits(self):
        self.assertEqual((DEFAULT_PARAMS['link_sabm'], DEFAULT_PARAMS['link_tries_fast'],
                          DEFAULT_PARAMS['link_pause_max']), (5, 6, 1800))
        self.assertEqual(PARAM_LIMITS['link_pause_max'], (600, 7200))

    def test_pause_sequence(self):
        pauses = [self.e.links.retry_pause(n) for n in range(1, 11)]
        self.assertEqual(pauses, [30, 60, 120, 240, 480, 600, 1200, 1800, 1800, 1800])
        self.e.params['link_pause_max'] = 600           # old behaviour: never longer than 600 s
        self.assertEqual(self.e.links.retry_pause(9), 600)
        self.e.params['link_tries_fast'] = 2
        self.e.params['link_pause_max'] = 7200
        self.assertEqual([self.e.links.retry_pause(n) for n in (2, 3, 4, 5, 6)], [60, 1200, 2400, 4800, 7200])

    def _dead_hour(self, seconds=3600):
        """The neighbour never answers: every try fails at once (link_failed), count the tries."""
        tries = 0
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.e.links.tick()
            while self.e.links._requests:
                action, peer = self.e.links._requests.popleft()
                if action == 'connect':
                    tries += 1
                    peer.set_link_state('down')
            self.clock.now += 1
        return tries

    def test_dead_neighbour_first_hour_and_later(self):
        first = self._dead_hour()
        later = self._dead_hour()
        sabm = DEFAULT_PARAMS['link_sabm']
        # tries at 0, 30, 90, 210, 450, 930, 1530, 2730 s; then every 1800 s
        self.assertEqual(first, 8)
        self.assertEqual(later, 2)
        self.assertLessEqual(first * sabm, 40)              # TNN: about 93 SABM in every hour
        self.assertLessEqual(later * sabm, 10)

    def test_frame_of_the_neighbour_ends_the_pause(self):
        self._dead_hour()
        self.assertGreater(self.peer.next_connect, self.clock.now + 60)
        self.e._handle(('ui', 0, dict(from_call_str=NBR, via_calls_str=[], payload=b'')))
        self.assertEqual((self.peer.connect_tries, self.peer.next_connect), (0, 0.0))
        self.e.links.tick()
        self.assertIn(('connect', self.peer), list(self.e.links._requests))

    def test_sysop_connects_at_once(self):
        self._dead_hour()
        self.e._handle(('gui', 'reconnect', NBR, 0))
        self.assertEqual(self.peer.connect_tries, 0)
        self.e._handle(('gui', 'measure', NBR, 0))      # the measure button on a link that is down
        self.e.links.tick()
        self.assertIn(('connect', self.peer), list(self.e.links._requests))

    def test_snapshot_shows_tries_and_pause(self):
        self._dead_hour()
        snap = self.peer.snapshot()
        self.assertEqual(snap['connect_tries'], 8)
        self.assertGreater(snap['pause_left'], 0)

    def test_link_max_sabm(self):
        outgoing = SimpleNamespace(is_incoming_conn=False, l3_link=self.e)
        self.assertEqual(self.e.link_max_sabm(outgoing), 5)
        self.assertEqual(self.e.link_max_sabm(SimpleNamespace(is_incoming_conn=True, l3_link=self.e)), 0)
        self.assertEqual(self.e.link_max_sabm(SimpleNamespace(is_incoming_conn=False, l3_link=None)), 0)
        self.e.params['link_sabm'] = 0
        self.assertEqual(self.e.link_max_sabm(outgoing), 0)
        self.assertEqual(self.e.link_max_sabm(object()), 0)  # never raises


if __name__ == '__main__':
    unittest.main()
