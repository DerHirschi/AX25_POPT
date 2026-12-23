"""
R46 digi steps (DEV-NetRom DEV-NetRom/berichte/BEFUND_DIGI_L2_R46.md, decisions KOORDINATION), DEV-AX25.

S1 (B1): a digi station without SSID matched only by its base call: a via SSID that is neither in digi_ssids nor a
port is another device of that call - no DM, no digipeat (TNN 1.79 T5: silence), counted as foreign_ssid. Before:
DM (rule 'ssid', no port) or a second digipeat next to the real device. Simulation tests/digi_sim.py (A -> C via
PoPT's digi D), calls invented (MD<n>xxx).
"""
import unittest

from ax25.ax25_l3.ax25Digi import digi_ssids
from cfg.cfg_schema import validate
from cfg.default_config import getNew_digi_cfg
from digi_sim import DigiSim, CALL_A, CALL_C


def _foreign(sim):
    return sum(p.digi_snapshot()['frames'].get('foreign_ssid', 0) for p in sim.ports.values())


class TestS1ForeignSsid(unittest.TestCase):
    def test_ssid_without_port_is_silence_not_dm(self):
        """ BEFUND P1: SABM via MD2DIG-7, only port 1 - before a DM from PoPT """
        with DigiSim(digi_ssid=7) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertGreaterEqual(_foreign(sim), 1)
            self.assertEqual(sim.ports[1].digi_snapshot()['frames'].get('no_port', 0), 0)

    def test_ssid_with_port_still_works(self):
        """ BEFUND P2: port 7 exists - the rule 'SSID = port' as before """
        with DigiSim(ports=(1, 7), digi_ssid=7) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D7'), [f'{CALL_A}>{CALL_C},MD2DIG-7* SABM'])
            self.assertEqual(_foreign(sim), 0)

    def test_station_call_itself_unchanged(self):
        """ SSID 0 is the station call exactly: still ours (DM when the rule finds no port, S11/D5) """
        with DigiSim(digi_ssid=0) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1')[0], f'{CALL_C}>{CALL_A},MD2DIG* DM')
            self.assertEqual(_foreign(sim), 0)

    def test_listed_ssid_is_ours(self):
        """ digi_ssids [7]: ours even without port 7 (the rule finds no port: DM as for the station call) """
        with DigiSim(digi_ssid=7, digi_cfg=dict(digi_ssids=[7])) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1')[0], f'{CALL_C}>{CALL_A},MD2DIG-7* DM')
            self.assertEqual(_foreign(sim), 0)

    def test_list_excludes_a_port_ssid(self):
        """ digi_ssids [1]: SSID 7 belongs to another device even though port 7 exists """
        with DigiSim(ports=(1, 7), digi_ssid=7, digi_cfg=dict(digi_ssids=[1])) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1') + sim.mon('D7'), [])
            self.assertGreaterEqual(_foreign(sim), 1)

    def test_rule_rx_foreign_ssid_not_repeated(self):
        """ not only the rule 'ssid': with 'rx' PoPT used to digipeat next to the other device """
        with DigiSim(digi_ssid=5, digi_cfg=dict(tx_port_rule='rx')) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])
        with DigiSim(digi_ssid=5, digi_cfg=dict(tx_port_rule='rx', digi_ssids=[5])) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D1')[0], f'{CALL_A}>{CALL_C},MD2DIG-5* SABM')

    def test_simple_digi_and_ui(self):
        for managed in (False, True):
            with DigiSim(digi_ssid=7, a_connects=False, digi_cfg=dict(managed_digi=managed)) as sim:
                sim.send_from_a('UI')
                sim.run_for(10)
                self.assertEqual(sim.mon('D1'), [], managed)
                self.assertEqual(_foreign(sim), 1, managed)
            with DigiSim(digi_ssid=7, a_connects=False, digi_cfg=dict(managed_digi=managed)) as sim:
                sim.send_from_a('SABM')
                sim.run_for(10)
                self.assertEqual(sim.mon('D1'), [], managed)
            with DigiSim(ports=(1, 7), digi_ssid=7, a_connects=False, digi_cfg=dict(managed_digi=managed)) as sim:
                sim.send_from_a('UI')
                sim.run_for(10)
                self.assertTrue(sim.mon('D1') or sim.mon('D7'), managed)


class TestDigiSsidsValue(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(digi_ssids({}), ())
        self.assertEqual(digi_ssids(None), ())
        self.assertEqual(digi_ssids(dict(digi_ssids=[7, 1, 7])), (1, 7))
        self.assertEqual(digi_ssids(dict(digi_ssids='2, 3 kaputt')), (2, 3))
        self.assertEqual(digi_ssids(dict(digi_ssids=[0, 16, -1, True, None, 'x', '4'])), (4,))
        self.assertEqual(digi_ssids(dict(digi_ssids=5)), ())

    def test_default_and_schema(self):
        self.assertEqual(getNew_digi_cfg()['digi_ssids'], [])
        ok, value, _err = validate('digi_cfg.MD2DIG.digi_ssids', [1, 7])
        self.assertTrue(ok)
        self.assertEqual(value, [1, 7])
        self.assertFalse(validate('digi_cfg.MD2DIG.digi_ssids', [16])[0])
        self.assertFalse(validate('digi_cfg.MD2DIG.digi_ssids', 7)[0])


if __name__ == '__main__':
    unittest.main()
