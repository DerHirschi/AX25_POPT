"""
PRIO 36: snapshot part 'status' carries links_up / links_total / auto_up and a short problem code,
so the main window can show the router icon (green / yellow) without own routing logic.
"""
import unittest

from core.routing.constants import INP, THENET, LOCAL
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


def engine(*peers, running=True, enabled=True, age=600.0):
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = enabled
    eng._running = running
    eng._started -= age
    eng.db.set_peers(list(peers))
    return eng


def status(eng):
    with eng.db.lock:
        return eng.build_snapshot({'status'})['status']


def up(peer, contime=1000.0):
    peer.link_state = 'up'
    peer.contime = contime
    return peer


class TestLinkHealth(unittest.TestCase):
    def test_all_up(self):
        st = status(engine(up(Peer(dict(call='MD1AAA', typ=INP))), up(Peer(dict(call='MD2BBB', typ=INP)))))
        self.assertEqual((st['links_up'], st['links_total'], st['auto_up'], st['problem']), (2, 2, 0, None))

    def test_routing_off_or_stopped(self):
        self.assertIsNone(status(engine(Peer(dict(call='MD1AAA', typ=INP)), enabled=False))['problem'])
        st = status(engine(up(Peer(dict(call='MD1AAA', typ=INP))), running=False))
        self.assertEqual(st['problem'], 'not_running')

    def test_no_links_up_after_grace(self):
        self.assertIsNone(status(engine(Peer(dict(call='MD1AAA', typ=INP)), age=10))['problem'])   # starting
        self.assertEqual(status(engine(Peer(dict(call='MD1AAA', typ=INP))))['problem'], 'no_links_up')

    def test_lost_neighbour(self):
        lost = up(Peer(dict(call='MD2BBB', typ=INP)))
        lost.link_state = 'down'
        st = status(engine(up(Peer(dict(call='MD1AAA', typ=INP))), lost, age=10))
        self.assertEqual((st['links_up'], st['problem']), (1, 'neighbour_lost'))
        only = up(Peer(dict(call='MD2BBB', typ=INP)))
        only.link_state = 'connecting'
        self.assertEqual(status(engine(only, age=10))['problem'], 'no_links_up')   # was up: no grace

    def test_not_counted(self):
        """Local stations, own PoPT stations, disabled links; N- on demand links come and go."""
        local = Peer(dict(call='MD3BOX', typ=LOCAL))
        own = Peer(dict(call='MD4BOX', typ=LOCAL, internal=True))
        off = Peer(dict(call='MD5OFF', typ=INP, enabled=False))
        demand = up(Peer(dict(call='MD6DEM', typ=THENET)))
        demand.link_state = 'down'
        st = status(engine(local, own, off, demand))
        self.assertEqual((st['links_up'], st['links_total'], st['problem']), (0, 1, None))
        self.assertIsNone(status(engine(local, own))['problem'])                    # nothing expected

    def test_auto_links(self):
        auto = up(Peer(dict(call='MD7AUT', typ=INP)))
        auto.auto = True
        st = status(engine(Peer(dict(call='MD1AAA', typ=INP)), auto))
        self.assertEqual((st['links_up'], st['links_total'], st['auto_up'], st['problem']), (0, 1, 1, None))
        auto.link_state = 'down'
        self.assertEqual(status(engine(auto))['problem'], None)                     # auto link gone: normal


if __name__ == '__main__':
    unittest.main()
