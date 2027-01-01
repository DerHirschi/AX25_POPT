import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>DIREWOLF-74 Fund 2 (R83, live log of the user): a new TNC2-EMU port with radio port 'internal' saved
in the port window - only the B half of the INTERN pair came up, with peer = the emulator itself ('INTERN: port 5
is no INTERN port (TNC2-EMU)'), and port 5 was set up twice at once ('reinit_port-5 is already running').
Cause: the port window creates the pair before it stores the new emulator; the emulator's number was still free,
so A took it, and the emulator's save overwrote A. The start of the pair then reinit port 5 (as A) besides the
window's own reinit of the emulator. Fix (ax25/ax25_ports/tnc_emu/setup.create_intern_pair): the emulator's
number is never one of the pair. The console/wizard way stored the emulator first and was right already.
"""
import unittest

from cfg.default_config import getNew_port_cfg
from tests.test_intern_port import FakeStore


class TestPairOfANewEmulator(unittest.TestCase):
    def setUp(self):
        from gui.settings.port_settings import tnc2emu_model as tm
        self.tm = tm
        # ports 0-4 taken; the new emulator gets 5 and is not stored yet (as in the port window)
        self.store = FakeStore({i: dict(parm_PortTyp='AXIP') for i in range(5)},
                               {'MD1POP': dict(stat_parm_cli='NODE')})

    def save_like_the_port_window(self, parm):
        """ tab._set_vars_to_cfg: the pair first (radio port 'internal'), then the emulator's own config """
        tm = self.tm
        ids = None
        if parm.get('radio_port') == tm.INTERN_RADIO:
            ids = tm.create_intern_pair(self.store, parm, 5, getNew_port_cfg, ('A', 'B'))
        self.store.set_port_CFG_fm_id(5, dict(parm_PortNr=5, parm_PortTyp='TNC2-EMU', parm_tnc2emu=dict(parm)))
        return ids

    def test_first_save_makes_both_halves_crosswise(self):
        parm = dict(radio_port=self.tm.INTERN_RADIO, mycalls=['TNC2'])
        ids = self.save_like_the_port_window(parm)
        self.assertEqual(ids, (6, 7))
        self.assertNotIn(5, ids)                                        # the pair's start never reinits port 5
        ports = self.store.ports
        self.assertEqual(ports[5]['parm_PortTyp'], 'TNC2-EMU')
        self.assertEqual((ports[6]['parm_PortTyp'], ports[6]['parm_intern_peer']), ('INTERN', 7))
        self.assertEqual((ports[7]['parm_PortTyp'], ports[7]['parm_intern_peer']), ('INTERN', 6))
        self.assertEqual(ports[5]['parm_tnc2emu']['radio_port'], 7)    # B is the emulator's radio port
        self.assertEqual(ports[6]['parm_StationCalls'], ['MD1POP'])

    def test_second_save_makes_no_second_pair(self):
        parm = dict(radio_port=self.tm.INTERN_RADIO, mycalls=['TNC2'])
        self.save_like_the_port_window(parm)
        before = dict(self.store.ports)
        again = dict(self.store.ports[5]['parm_tnc2emu'])
        self.assertIsNone(self.save_like_the_port_window(again))
        self.assertEqual(sorted(self.store.ports), sorted(before))
        self.assertEqual(self.store.ports[5]['parm_tnc2emu']['radio_port'], 7)

    def test_stored_emulator_as_before(self):
        """ an emulator already stored (saved again with 'internal'): as before, its number is taken anyway """
        self.store.set_port_CFG_fm_id(5, dict(parm_PortNr=5, parm_PortTyp='TNC2-EMU'))
        parm = dict(radio_port=self.tm.INTERN_RADIO, mycalls=['TNC2'])
        self.assertEqual(self.tm.create_intern_pair(self.store, parm, 5, getNew_port_cfg), (6, 7))

    def test_no_two_free_numbers_besides_the_emulator(self):
        store = FakeStore({i: dict(parm_PortTyp='AXIP') for i in range(8)}, {})     # 8 and 9 free
        parm = dict(radio_port=self.tm.INTERN_RADIO, mycalls=['TNC2'])
        self.assertIsNone(self.tm.create_intern_pair(store, parm, 8, getNew_port_cfg))   # 8 is the emulator
        self.assertEqual(sorted(store.ports), list(range(8)))


if __name__ == '__main__':
    unittest.main()
