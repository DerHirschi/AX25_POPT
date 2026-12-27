"""
R72 gap audit: the window "Fern-GPIO" (gui/automation/guiRemoteGpio.py) keeps port and path per peer in the GUI
config (gui_main_parm.gui_remote_gpio_peers, remote_gpio_view.peer_way / with_way). Before, choosing another peer
reset the port to the first one and left the path of the peer before in the field (opened over the wrong digis).

The window runs on the real facade as in test_gui_remote_gpio_r72 (WindowTest); the mirror is frozen like the
real client gives it (core.ui_port.plain.freeze) and takes set_gui like the GUI mirror.
"""
import unittest

import gui.automation.remote_gpio_view as view
from core.ui_port.plain import freeze, plain
from test_gui_remote_gpio_r72 import Facade, WindowTest
from test_prp_gpio_client import OP, PI

PI2 = 'MD5PIB'


class Mirror:
    """ the GUI mirror: frozen areas out, set_gui in (as gui/guiMain/ui_access.gui_cfg_merge uses it) """

    def __init__(self, ways):
        self.main = {'gui_netmap_filters': {}, view.PEER_WAYS_KEY: ways}
        self.sets = []
        self.cfgs = freeze(plain({1: {'parm_PortName': 'VHF', 'parm_StationCalls': [OP]},
                                  3: {'parm_PortName': 'UHF', 'parm_StationCalls': [OP]}}))

    def get_port_CFGs(self):
        return self.cfgs

    def get_CFG_by_key(self, key):
        return freeze(plain(self.main)) if key == 'gui_main_parm' else None

    def set_gui(self, area, values):
        self.sets.append(area)
        self.main = dict(values)


class TestPeerWay(unittest.TestCase):
    def test_read_and_broken(self):
        raw = freeze(plain({PI: {'port': 3, 'vias': ['MD2DIG', 'MD3DIG']}}))
        self.assertEqual(view.peer_way(raw, PI.lower()), (3, 'MD2DIG, MD3DIG'))
        self.assertEqual(view.peer_way(raw, PI2), (None, ''))
        for bad in (None, [], 'x', {PI: 'x'}, {PI: {'port': '3', 'vias': 'MD2DIG'}}, {PI: {'port': True}}):
            self.assertEqual(view.peer_way(bad, PI), (None, ''), bad)
        self.assertEqual(view.peer_way({PI: {'port': 1, 'vias': ['A1', 'A2', 'A3', 5]}}, PI), (1, 'A1, A2'))

    def test_with_way_newest_last_and_limited(self):
        raw = freeze(plain({'MD%dAAA' % n: {'port': 1, 'vias': []} for n in range(view.PEER_WAYS_MAX)}))
        out = view.with_way(raw, 'md0aaa', 2, ('MD2DIG',))
        self.assertEqual(list(out)[-1], 'MD0AAA')
        self.assertEqual(out['MD0AAA'], {'port': 2, 'vias': ['MD2DIG']})
        out = view.with_way(out, PI, 1, ())
        self.assertEqual(len(out), view.PEER_WAYS_MAX)
        self.assertNotIn('MD1AAA', out)                                 # the oldest dropped
        self.assertEqual(view.with_way(None, PI, 'x', ()), {PI: {'port': None, 'vias': []}})


class WaysTest(WindowTest):
    ways = {}

    def facade(self):
        f = Facade()
        f.pairs.append([OP, PI2])
        return f

    def make_mirror(self, _cfgs):
        self.mirror = Mirror(self.ways)
        return self.mirror

    def opened(self):
        return [(c['peer'], c['port_id'], c['vias']) for c in self.f.calls if c['op'] == 'open']

    def choose(self, peer):
        self.win._peer_var.set(peer)
        self.win._peer_chosen()


class TestWaysKept(WaysTest):
    def test_port_and_path_per_peer(self):
        self.choose(PI)
        self.win._port_var.set('3')
        self.win._path_var.set('MD2DIG')
        self.win._open_peer()
        self.assertEqual(view.peer_way(self.mirror.main[view.PEER_WAYS_KEY], PI), (3, 'MD2DIG'))
        self.choose(PI2)                                                # unknown: first port, no path
        self.assertEqual((self.win._port_var.get(), self.win._path_var.get()), ('1', ''))
        self.choose(PI)
        self.assertEqual((self.win._port_var.get(), self.win._path_var.get()), ('3', 'MD2DIG'))
        self.assertEqual(self.opened()[-1], (PI, 3, 'MD2DIG'))
        self.assertEqual(self.mirror.main['gui_netmap_filters'], {})    # the other keys of the area stay

    def test_nothing_written_without_a_change(self):
        self.choose(PI)
        self.win._port_var.set('3')
        self.win._open_peer()
        n = len(self.mirror.sets)
        self.choose(PI2)
        self.choose(PI)
        self.assertEqual(len(self.mirror.sets), n + 1)                  # PI2 once, PI again unchanged


class TestKeptWayAtStart(WaysTest):
    ways = {PI: {'port': 3, 'vias': ['MD2DIG']}, PI2: {'port': 9, 'vias': []}}

    def test_kept_way_used_and_a_gone_port_not(self):
        self.assertEqual(self.opened()[0], (PI, 3, 'MD2DIG'))           # the window opens the first peer so
        self.choose(PI2)
        self.assertEqual(self.win._port_var.get(), '1')                 # port 9 no longer has the own call


if __name__ == '__main__':
    unittest.main()
