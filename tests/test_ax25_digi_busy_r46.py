"""
R46 L1/L3 (NETROM-101, DEV-NetRom/berichte/BEFUND_DIGI_L2_R46.md section 6): the address of a link is its UID.
- L3: the managed digi does not set up an onward link whose address is in use (a link on the sending port, the
  onward link of another digi, a link connection). With the full path (as before) that happens when the caller
  has a link to the target with the same path already, e.g. connected on from the node. The caller gets a DM, as from TNN 1.79 ('link already there',
  test net 23.12.); the existing link stays.
- L1: an outgoing link under a call that is not one of our stations (digi: the caller's call) never takes
  another SSID when its address is in use; it is refused. Our own calls keep the next free SSID as before.
Calls are free inventions (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Digi
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from cfg.logger_config import logger
from digi_sim import DigiSim, CALL_A, CALL_C
from tests.log_assert import assert_no_logs

DIGI_2 = 'MD2DIG-2'


def _outgoing(sim):
    return [ev for ev in sim.events if ev[0] == 'outgoing']


class TestAddressInUse(unittest.TestCase):
    """ A connects C via D-2 (in on port 1, onward on port 2). The onward address MD3CCC:MD1AAA:MD2DIG-2 is in
    use on port 2 already, e.g. A is logged in on the node and connected on to C from there: that link goes out
    as A via MD2DIG-2 as well. Before, the port sent A's onward link as MD1AAA-1. """

    TAKEN = f'{CALL_C}:{CALL_A}:{DIGI_2}'

    def _sim(self, taken_on=2, **cfg):
        sim = DigiSim(ports=(1, 2, 3), digi_ssid=2, digi_cfg=cfg or None)
        self.addCleanup(sim.close)
        # an idle link with that address (made like an outgoing link of the node, it sends nothing)
        self.first, _msg = sim.handler.connection_manager.new_outgoing_connection(
            dest_call=CALL_C, own_call=CALL_A, via_calls=[DIGI_2], port_id=taken_on)
        self.assertEqual(self.first.uid, self.TAKEN)
        sim.events.clear()
        return sim

    def test_dm_to_caller_existing_link_stays(self):
        sim = self._sim()
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertIn(f'{CALL_C}>{CALL_A},{DIGI_2}* DM', sim.mon('D1'))
        self.assertFalse(sim.a_up())
        self.assertIs(sim.ports[2].connections[self.TAKEN], self.first)
        self.assertGreaterEqual(sim.ports[1]._digi_frames.get('busy'), 1)
        self.assertFalse([m for p in sim.ports for m in sim.mon(f'D{p}') if m.startswith(f'{CALL_A}-')])

    def test_without_dm_on_fail_silent(self):
        sim = self._sim(digi_dm_on_fail=False)
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertFalse([m for m in sim.mon('D1') if m.endswith(' DM')])
        self.assertIs(sim.ports[2].connections[self.TAKEN], self.first)

    def test_counter_check_same_address_on_another_port(self):
        # the address is a link of port 3; the onward link goes out on port 2: no collision
        sim = self._sim(taken_on=3)
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(len(_outgoing(sim)), 1)
        self.assertFalse(sim.ports[1]._digi_frames.get('busy'))

    def test_onward_link_of_another_digi(self):
        # the digi tables: another digi's onward link with this address (looked up for the sending port)
        with DigiSim(ports=(1, 2), digi_ssid=2) as sim:
            other = ax25Digi.AX25DigiConnection.__new__(ax25Digi.AX25DigiConnection)
            other._tx_conn = SimpleNamespace(uid=self.TAKEN, port_id=2)
            sim.ports[1]._digi_connections['other'] = other
            probe = ax25Digi.AX25DigiConnection.__new__(ax25Digi.AX25DigiConnection)
            probe._port_handler = sim.handler
            probe._ax25_conf = dict(from_call_str=CALL_A)
            self.assertEqual(probe._onward_link_taken(2, CALL_C, [DIGI_2]), 'onward link of another digi')
            self.assertEqual(probe._onward_link_taken(-1, CALL_C, [DIGI_2]), 'onward link of another digi')
            self.assertEqual(probe._onward_link_taken(1, CALL_C, [DIGI_2]), '')
            self.assertEqual(probe._onward_link_taken(2, CALL_C, ['MD2DIG-1']), '')
            self.assertEqual(probe._onward_link_taken(2, 'MD3DDD', [DIGI_2]), '')


class TestLinkConnection(unittest.TestCase):
    def test_address_of_a_link_connection(self):
        with DigiSim() as sim:
            sim.handler.connection_manager.link_connections[f'{CALL_C}:{CALL_A}:MD2DIG-1'] = (object(), '')
            sim.run_for(15)
            self.assertEqual(_outgoing(sim), [])
            self.assertIn(f'{CALL_C}>{CALL_A},MD2DIG-1* DM', sim.mon('D1'))
            self.assertFalse(sim.a_up())

    def test_counter_check_free(self):
        with DigiSim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(len(_outgoing(sim)), 1)


class TestOwnCallOnly(unittest.TestCase):
    """ L1: AX25Port._new_connection """

    def setUp(self):
        self.port = AX25Port.__new__(AX25Port)
        self.port.port_id = 2
        self.port.connections = {}
        self.made = []
        patches = [
            mock.patch.object(port_mod.POPT_CFG, 'get_stat_CFG_keys', lambda: ['MD5OWN', 'MD5OWN-3']),
            mock.patch.object(port_mod, 'AX25Conn', lambda frame, **kw: self.made.append(
                frame.from_call.call_str) or frame.from_call.call_str),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _new(self, src):
        frame = AX25Frame(dict(from_call_str=src, to_call_str=CALL_C, via_calls=['MD2DIG-1']))
        return self.port._new_connection(ax25_frame=frame)

    def test_caller_call_is_not_changed(self):
        self.port.connections[f'{CALL_C}:{CALL_A}:MD2DIG-1'] = 'first'
        with self.assertLogs(logger, 'WARNING') as cm:
            self.assertFalse(self._new(CALL_A))
        self.assertEqual(self.made, [])
        self.assertIn('SSID kept', cm.output[0])

    def test_caller_reverse_address_is_refused_too(self):
        self.port.connections[f'{CALL_A}:{CALL_C}:MD2DIG-1'] = 'first'
        with self.assertLogs(logger, 'WARNING'):
            self.assertFalse(self._new(CALL_A))
        self.assertEqual(self.made, [])

    def test_own_call_takes_next_ssid_as_before(self):
        self.port.connections[f'{CALL_C}:MD5OWN:MD2DIG-1'] = 'first'
        with self.assertLogs(logger, 'WARNING'):
            self.assertEqual(self._new('MD5OWN'), 'MD5OWN-1')
        self.assertIn(f'{CALL_C}:MD5OWN-1:MD2DIG-1', self.port.connections)

    def test_free_address_unchanged(self):
        with assert_no_logs(self, logger, 'WARNING'):
            self.assertEqual(self._new(CALL_A), CALL_A)


if __name__ == '__main__':
    unittest.main()
