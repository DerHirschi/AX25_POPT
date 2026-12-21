"""
PRIO 38 D5 (DEV-AX25/berichte/BERICHT_DIGI_L2.md): digi options, all off by default - UI duplicate window,
alias call, explicit sending port rule, counters of frames not repeated. Runs in the three-station simulation
(tests/digi_sim.py). Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from ax25.ax25_l3.ax25Digi import tx_port_rule
from cfg.default_config import getNew_digi_cfg
from digi_sim import DigiSim, CALL_A, CALL_C

ALIAS = 'MD2RLY'


class TestDefaults(unittest.TestCase):
    def test_off_by_default(self):
        cfg = getNew_digi_cfg()
        self.assertEqual((cfg['tx_port_rule'], cfg['digi_alias'], cfg['ui_dupe_sec'], cfg['ui_mh_rx_port']),
                         ('', '', 0, False))

    def test_rule_from_the_old_switches(self):
        self.assertEqual(tx_port_rule(getNew_digi_cfg()), 'ssid')
        self.assertEqual(tx_port_rule(dict(digi_ssid_port=False)), 'mh')
        self.assertEqual(tx_port_rule(dict(digi_ssid_port=False, digi_auto_port=False)), 'rx')
        self.assertEqual(tx_port_rule(dict(tx_port_rule='rx', digi_ssid_port=True)), 'rx')
        self.assertEqual(tx_port_rule(dict(tx_port_rule='x')), 'ssid')


class TestUiDupes(unittest.TestCase):
    def test_off_repeats_every_copy(self):
        for managed in (False, True):
            with DigiSim(digi_cfg=dict(managed_digi=managed), a_connects=False) as sim:
                for _ in range(2):
                    sim.send_from_a('UI')
                    sim.run_for(5)
                self.assertEqual(len(sim.mon('D1')), 2, managed)

    def test_window(self):
        for managed in (False, True):
            with DigiSim(digi_cfg=dict(managed_digi=managed, ui_dupe_sec=30), a_connects=False) as sim:
                sim.send_from_a('UI')
                sim.run_for(5)
                sim.send_from_a('UI')                       # same UI again: not repeated
                sim.send_from_a('UI', payload=b'other')     # other payload: repeated
                sim.run_for(40)
                sim.send_from_a('UI')                       # window over: repeated
                sim.run_for(5)
                self.assertEqual(len(sim.mon('D1')), 3, managed)
                self.assertEqual(sim.ports[1].digi_snapshot()['frames']['dupe'], 1)


class TestAlias(unittest.TestCase):
    def test_managed_connect_via_alias(self):
        # the alias SSID is no port number: with the rule 'ssid' the receiving port sends
        with DigiSim(ports=(1, 2), digi_cfg=dict(digi_alias=ALIAS), a_via=[ALIAS]) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D1')[0], f'{CALL_A}>{CALL_C},{ALIAS}* SABM')
            self.assertEqual(sim.mon('D2'), [])

    def test_simple_ui_via_alias(self):
        with DigiSim(digi_cfg=dict(managed_digi=False, digi_alias=ALIAS.lower()), a_connects=False) as sim:
            sim.send_from_a('UI', vias=[ALIAS])
            sim.run_for(5)
            self.assertEqual(sim.mon('D1'), [f'{CALL_A}>{CALL_C},{ALIAS}* UI'])

    def test_no_alias_no_repeat(self):
        with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False) as sim:
            sim.send_from_a('UI', vias=[ALIAS])
            sim.send_from_a('UI', vias=[ALIAS + '-1'])
            sim.run_for(5)
            self.assertEqual(sim.mon('D1'), [])

    def test_alias_exact_ssid(self):
        with DigiSim(digi_cfg=dict(managed_digi=False, digi_alias=ALIAS), a_connects=False) as sim:
            sim.send_from_a('UI', vias=[ALIAS + '-1'])
            sim.run_for(5)
            self.assertEqual(sim.mon('D1'), [])


class TestTxPortRule(unittest.TestCase):
    def test_rx_rule_stays_on_the_receiving_port(self):
        # SSID 2 would mean port 2 with the rule 'ssid' (test_cross_port_by_ssid)
        with DigiSim(ports=(1, 2), digi_ssid=2, digi_cfg=dict(tx_port_rule='rx')) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D2'), [])
            self.assertEqual(sorted(c.port_id for c in sim.d_conns()), [1, 1])

    def test_mh_rule_ui_dropped_by_default(self):
        # as before: the UI looks up port -1 and is dropped (R25A SOLL-3: new radio behaviour only by option)
        with DigiSim(ports=(1, 2), digi_ssid=2, a_connects=False,
                     digi_cfg=dict(digi_ssid_port=False, digi_auto_port=True)) as sim:
            from unittest import mock
            from ax25.ax25_l3 import ax25Digi
            with mock.patch.object(ax25Digi, 'logger') as log:
                sim.send_from_a('UI')
                sim.run_for(5)
            log.warning.assert_not_called()
            self.assertEqual(sim.mon('D1') + sim.mon('D2'), [])
            frames = sim.ports[1].digi_snapshot()['frames']
            self.assertEqual((frames.get('ui_mh_drop'), frames.get('no_port', 0)), (1, 0))   # R26: own counter

    def test_mh_rule_ui_on_the_receiving_port_by_option(self):
        with DigiSim(ports=(1, 2), digi_ssid=2, a_connects=False,
                     digi_cfg=dict(digi_ssid_port=False, digi_auto_port=True, ui_mh_rx_port=True)) as sim:
            sim.send_from_a('UI')
            sim.run_for(5)
            self.assertEqual(sim.mon('D1'), [f'{CALL_A}>{CALL_C},MD2DIG-2* UI'])

    def test_ui_no_port_counted(self):
        with DigiSim(digi_ssid=0, a_connects=False) as sim:
            sim.send_from_a('UI')
            sim.run_for(5)
            self.assertEqual(sim.mon('D1'), [])
            self.assertEqual(sim.ports[1].digi_snapshot()['frames']['no_port'], 1)


class TestCounters(unittest.TestCase):
    def test_blocked_and_vias(self):
        vias = ['MD2DIG-1'] + [f'MD4XX{i}' for i in range(8)]
        with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False, block={'MD1AAA': 1}) as sim:
            sim.send_from_a('UI')
            sim.send_from_a('UI', vias=vias)
            sim.run_for(5)
            frames = sim.ports[1].digi_snapshot()['frames']
            self.assertEqual((frames['blocked'], frames['vias'], frames['rx']), (1, 1, 0))


if __name__ == '__main__':
    unittest.main()
