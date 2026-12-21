"""
R34 (B-0345): digi mode chain and switching at runtime. Settings tab 'Digipeater': checkbox 'L3-Digi' =
digi_cfg[call]['managed_digi'] (gui/settings/digi_model.py); the port reads digi_cfg per frame
(ax25Port._rx_managed_digi): on = managed digi (own link per hop), off = frames are only repeated (L2).
A saved change applies at once, also to links that run through the digi.
Calls are free inventions (MD<n>xxx).
"""
import unittest

from digi_sim import DIGI, DigiSim
from gui.settings import digi_model


def _data(n, seed):
    return bytes((seed * 31 + i) % 26 + 65 for i in range(n))


class TestChain(unittest.TestCase):
    def test_checkbox_is_managed_digi(self):
        for checked in (True, False):
            form = digi_model.form_from_cfg({})
            form['managed_digi'] = checked
            cfg, errors = digi_model.collect(form, {})
            self.assertEqual((cfg['managed_digi'], errors), (checked, []))
            self.assertEqual(digi_model.form_from_cfg(cfg)['managed_digi'], checked)

    def test_default_is_managed(self):
        self.assertTrue(digi_model.form_from_cfg({})['managed_digi'])


class TestModes(unittest.TestCase):
    def test_l3_own_links(self):
        with DigiSim(digi_cfg=dict(managed_digi=True)) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.digi_entries(), 1)
            self.assertEqual(len(sim.d_conns()), 2)

    def test_l2_only_repeats(self):
        with DigiSim(digi_cfg=dict(managed_digi=False)) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual((sim.digi_entries(), sim.d_conns()), (0, []))


class TestSwitchAtRuntime(unittest.TestCase):
    def test_l3_to_l2_running_link_goes_on(self):
        """ before: after the switch every frame of the running L3 link was dropped (it is in the digi table,
            the L2 branch repeats only frames of links that are not), both sides ran into N2 """
        with DigiSim(digi_cfg=dict(managed_digi=True)) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.cfg[DIGI]['managed_digi'] = False
            sim.a.tx_raw += _data(300, 1)
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= 300, max_s=300))
            self.assertEqual(bytes(sim.c.rx_data[:300]), _data(300, 1))

    def test_l3_to_l2_new_link_is_l2(self):
        with DigiSim(digi_cfg=dict(managed_digi=True)) as sim:
            sim.cfg[DIGI]['managed_digi'] = False           # switched before the first SABM
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual((sim.digi_entries(), sim.d_conns()), (0, []))

    def test_l2_to_l3_new_link_is_l3(self):
        with DigiSim(digi_cfg=dict(managed_digi=False)) as sim:
            sim.cfg[DIGI]['managed_digi'] = True
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.digi_entries(), 1)
            self.assertEqual(len(sim.d_conns()), 2)


if __name__ == '__main__':
    unittest.main()
