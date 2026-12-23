"""
R46 candidate, digi hunt (NETROM-103): edge cases of S1-S5 and L1/L3 in digi_sim (DEV-NetRom/berichte/
BEFUND_DIGI_L2_R46.md section 7). These pin behaviour found right on the candidate:
- parm_digi_max_links (S5) frees its slot when a link ends or its setup fails; two callers in one round
  with limit 1: one goes on, the other gets DM
- address in use (L3) also in the mirrored direction; a re-call after the DM goes through once the address
  is free; every retry while it is taken gets its DM, nothing stays in the digi table
- SSID 15 (S1): not listed and no port -> silence; listed but no port 15 -> DM; alias with SSID: exact
- F1 (fix, NETROM-103): the same SABM heard on a second port while the first port's digi sets the link up
  is dropped; before, the second port answered DM (address in use: the first digi's onward link) and the
  caller's setup ended
Calls are free inventions (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from digi_sim import DigiSim, CALL_A, CALL_C
from test_ax25_l2_two_station_sim import SimConn

DIGI_2 = 'MD2DIG-2'
CALL_B = 'MD1BBB'
CALL_E = 'MD1EEE'


def _sabm(sim, from_call, vias=(DIGI_2,)):
    """ a SABM of another caller, sent on A's radio (D hears it like A's frames) """
    frame = AX25Frame(dict(from_call_str=from_call, to_call_str=CALL_C, via_calls=list(vias)))
    frame.ctl_byte.SABMcByte()
    frame.ctl_byte.pf = True
    frame.encode_ax25frame()
    sim.medium.radios['A'].send(bytes(frame.data_bytes))


def _outgoing(sim):
    return [ev[2] for ev in sim.events if ev[0] == 'outgoing']


def _dms_to(sim, call, port='D1'):
    return [m for m in sim.mon(port) if m.startswith(f'{CALL_C}>{call},') and m.endswith(' DM')]


def _sim(test, **kw):
    sim = DigiSim(**kw)
    test.addCleanup(sim.close)
    return sim


class TestMaxLinks(unittest.TestCase):
    """ S5 parm_digi_max_links = 1 on the receiving port """

    def _limited(self, **kw):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, **kw)
        sim.ports[1]._port_cfg['parm_digi_max_links'] = 1
        return sim

    def test_slot_free_after_disconnect(self):
        sim = self._limited()
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        _sabm(sim, CALL_B)
        sim.run_for(5)
        self.assertEqual(len(_dms_to(sim, CALL_B)), 1)
        sim.a.conn_disco()
        sim.run_for(30)
        self.assertTrue(sim.a.closed)
        self.assertEqual(sim.digi_entries(), 0)
        sim.events.clear()
        _sabm(sim, CALL_B)
        sim.run_for(5)
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_B}:{DIGI_2}'])

    def test_slot_free_after_failed_setup(self):
        # C never answers: the slot is taken while A's setup runs, A gets the DM (S10), then it is free
        sim = self._limited(c_present=False)
        sim.run_for(3)
        _sabm(sim, CALL_B)
        sim.run_for(3)
        self.assertEqual(len(_dms_to(sim, CALL_B)), 1)
        self.assertTrue(sim.run_until(lambda: sim.a.closed, max_s=900))
        self.assertEqual(len(_dms_to(sim, CALL_A)), 1)
        sim.run_for(5)
        self.assertEqual(sim.digi_entries(), 0)
        sim.events.clear()
        _sabm(sim, CALL_B)
        sim.run_for(3)
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_B}:{DIGI_2}'])

    def test_two_callers_in_one_round(self):
        sim = self._limited(a_connects=False)
        _sabm(sim, CALL_B)
        _sabm(sim, CALL_E)
        sim.run_for(4)
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_B}:{DIGI_2}'])
        self.assertEqual(len(_dms_to(sim, CALL_E)), 1)
        self.assertEqual(_dms_to(sim, CALL_B), [])

    def test_counter_check_no_limit(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, a_connects=False)
        _sabm(sim, CALL_B)
        _sabm(sim, CALL_E)
        sim.run_for(4)
        self.assertEqual(sorted(_outgoing(sim)), [f'{CALL_C}:{CALL_B}:{DIGI_2}', f'{CALL_C}:{CALL_E}:{DIGI_2}'])
        self.assertEqual(_dms_to(sim, CALL_E), [])


class TestAddressInUseEdges(unittest.TestCase):

    def _taken(self, sim, own, dest):
        conn, _msg = sim.handler.connection_manager.new_outgoing_connection(
            dest_call=dest, own_call=own, via_calls=[DIGI_2], port_id=2)
        sim.events.clear()
        return conn

    def test_mirrored_address(self):
        # C has a link to A with the mirrored address on the sending port
        sim = _sim(self, ports=(1, 2), digi_ssid=2)
        first = self._taken(sim, CALL_C, CALL_A)
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(len(_dms_to(sim, CALL_A)), 1)
        self.assertIs(sim.ports[2].connections[first.uid], first)

    def test_recall_after_dm_once_free(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2)
        first = self._taken(sim, CALL_A, CALL_C)
        self.assertTrue(sim.run_until(lambda: sim.a.closed, max_s=30))
        self.assertEqual(sim.digi_entries(), 0)
        del sim.ports[2].connections[first.uid]
        sim.events.clear()
        sim.a = SimConn(CALL_A, CALL_C, incoming=False, **sim.conn_kw)
        sim.a.via_calls = [DIGI_2]
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:{DIGI_2}'])

    def test_every_retry_gets_dm(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, a_connects=False)
        self._taken(sim, CALL_A, CALL_C)
        for _ in range(3):
            _sabm(sim, CALL_A)
            sim.run_for(0.5)
        sim.run_for(3)
        self.assertEqual(len(_dms_to(sim, CALL_A)), 3)
        self.assertEqual(sim.ports[1]._digi_frames.get('busy'), 3)
        self.assertEqual(sim.digi_entries(), 0)


class TestSsidEdges(unittest.TestCase):

    def test_ssid_15_not_listed_no_port_silent(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=15)
        sim.run_for(10)
        self.assertEqual(sim.mon('D1'), [])
        self.assertEqual(sim.ports[1]._digi_frames.get('foreign_ssid'), 1)

    def test_ssid_15_listed_without_port_dm(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=15, digi_cfg=dict(digi_ssids=[15]))
        sim.run_for(10)
        self.assertEqual(sim.mon('D1'), [f'{CALL_C}>{CALL_A},MD2DIG-15* DM'])
        self.assertEqual(sim.ports[1]._digi_frames.get('no_port'), 1)

    def test_alias_with_ssid_exact(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(digi_alias='MD9ALI-3'), a_via=['MD9ALI-3'])
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=40))

    def test_alias_without_ssid_not_for_other_ssid(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(digi_alias='MD9ALI'), a_via=['MD9ALI-3'])
        sim.run_for(20)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(sim.mon('D1'), [])


def _decoded_sabm(from_call=CALL_A):
    frame = AX25Frame(dict(from_call_str=from_call, to_call_str=CALL_C, via_calls=[DIGI_2]))
    frame.ctl_byte.SABMcByte()
    frame.ctl_byte.pf = True
    frame.encode_ax25frame()
    copy = AX25Frame()
    copy.decode_ax25frame(bytes(frame.data_bytes))
    return copy


class TestSameSabmOnSecondPort(unittest.TestCase):
    """ D has ports 1, 2, 3 on one channel (no port group): port 1 handles A's SABM (digi_sim), port 3 hears
    the same SABM as well """

    def test_second_port_silent_setup_goes_on(self):
        sim = _sim(self, ports=(1, 2, 3), digi_ssid=2)
        self.assertTrue(sim.run_until(lambda: bool(_outgoing(sim)), max_s=30))
        sim.ports[3].rx_handler(_decoded_sabm())
        sim.run_for(20)
        self.assertEqual(sim.mon('D3'), [])
        self.assertEqual(sim.ports[3]._digi_frames.get('sabm_copy'), 1)
        self.assertFalse(sim.ports[3]._digi_frames.get('busy'))
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(len(_outgoing(sim)), 1)

    def test_first_digi_still_without_links_counts_as_served(self):
        # AX25>NETROM-34 (1): before both links of the first digi run, is_done() is True; in setup it still
        # serves the caller (port with its own thread: the copy can come in exactly then)
        from types import SimpleNamespace
        sim = _sim(self, ports=(1, 2, 3), digi_ssid=2, a_connects=False)
        uid = _decoded_sabm().get_frame_conf()['uid']
        sim.ports[1]._digi_connections[uid] = SimpleNamespace(
            _rx_conn_uid=uid, _state=2, is_done=lambda: True, digi_crone=lambda: None, on_cleanup=lambda: None)
        sim.ports[3].rx_handler(_decoded_sabm())
        sim.run_for(0.1)
        self.assertEqual(sim.ports[3]._digi_frames.get('sabm_copy'), 1)
        self.assertEqual(_outgoing(sim), [])

    def test_counter_check_other_caller_on_second_port(self):
        # another caller on port 3 is no copy: its own digi and onward link
        sim = _sim(self, ports=(1, 2, 3), digi_ssid=2)
        self.assertTrue(sim.run_until(lambda: bool(_outgoing(sim)), max_s=30))
        sim.ports[3].rx_handler(_decoded_sabm(CALL_B))
        sim.run_for(2)
        self.assertIn(f'{CALL_C}:{CALL_B}:{DIGI_2}', _outgoing(sim))
        self.assertFalse(sim.ports[3]._digi_frames.get('sabm_copy'))


if __name__ == '__main__':
    unittest.main()
