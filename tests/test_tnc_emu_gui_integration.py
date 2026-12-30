"""DEV-TNC T8, shared part (review diff T8_GUI): port settings model, type list, texts, virtual ports."""
import os
import unittest

from cfg.default_config import getNew_port_cfg
from gui.settings.port_settings import model
from tests.display_ok import display_ok


class TestPortSettingsModel(unittest.TestCase):
    def cfg(self, **emu):
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=9, parm_PortTyp='TNC2-EMU', parm_PortName='TF',
                   parm_tnc2emu=dict(dict(radio_port=1, mycalls=['MD1ABC']), **emu))
        return cfg

    def test_kind_and_groups(self):
        self.assertEqual(model.kind_of('TNC2-EMU'), 'tnc2emu')
        self.assertEqual(model.groups_of('TNC2-EMU'), {'tnc2emu', 'stations', 'colors'})
        self.assertIn('TNC2-EMU', model.type_choices(['KISSTCP', 'TNC2-EMU']))

    def test_collect_round_trip(self):
        cfg = self.cfg(channels=4)
        form = model.form_from_cfg(cfg)
        self.assertEqual(form['tnc2emu']['channels'], '4')
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_tnc2emu']['channels'], 4)
        self.assertEqual(new['parm_PortParm'], ('', 0))
        self.assertFalse(new['parm_kiss_is_on'])
        self.assertFalse(model.needs_reinit(dict(cfg, **new), new))

    def test_collect_errors_block(self):
        cfg = self.cfg()
        form = model.form_from_cfg(cfg)
        form['tnc2emu']['radio_port'] = '9: TF'          # itself
        _new, errors = model.collect(cfg, form)
        self.assertEqual([e[:2] for e in errors], [('radio_port', 't2e_err_radio')])

    def test_radio_tab_keeps_calls_added_meanwhile(self):
        """ review GUI>TNC-1: the radio port tab, opened before the TNC2-EMU tab saved, must not drop the
        TNC call it never showed; calls it showed follow its checkboxes """
        radio = getNew_port_cfg()
        radio.update(parm_PortNr=1, parm_PortTyp='KISSTCP', parm_StationCalls=['MD1POP', 'MD1OLD', 'MD1DEL'])
        form = model.form_from_cfg(radio, station_keys=['MD1POP', 'MD1OLD'])
        form['stations'] = ['MD1POP']                     # user unchecked MD1OLD
        # MD1DEL: station deleted earlier, call left on the port - saving cleans it out as before
        live = dict(radio, parm_StationCalls=['MD1POP', 'MD1OLD', 'MD1DEL', 'MD1TNC'])
        new, errors = model.collect(radio, form, lambda pid: live if pid == 1 else {}, ['MD1POP', 'MD1OLD'])
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_StationCalls'], ['MD1POP', 'MD1TNC'])

    def test_virtual_port_lists(self):
        from core.routing.port_model import is_virtual_port as routing_virtual
        from gui.settings.port_settings.radio_ports import radio_cfg_ids
        self.assertTrue(routing_virtual({'parm_PortTyp': 'TNC2-EMU'}))
        self.assertEqual(radio_cfg_ids({1: {'parm_PortTyp': 'KISSTCP'}, 9: {'parm_PortTyp': 'TNC2-EMU'}}), [1])

    def test_texts_merged(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual(get_strTab('t2e_radio_port', 1), 'Radio port:')


@unittest.skipUnless(display_ok(), 'no display')
class TestTab(unittest.TestCase):
    def test_tab_builds_and_saves(self):
        """ PortSetTab with a TNC2-EMU port: view built, save creates the station and the radio port call """
        import tkinter as tk
        from tkinter import ttk
        from unittest.mock import MagicMock
        from cfg.popt_config import POPT_CFG
        from gui.settings.port_settings.tab import PortSetTab
        radio = getNew_port_cfg()
        radio.update(parm_PortNr=1, parm_PortTyp='KISSTCP', parm_PortName='VHF', parm_StationCalls=[])
        POPT_CFG.set_port_CFG_fm_id(1, radio)
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=9, parm_PortTyp='TNC2-EMU', parm_PortName='TF',
                   parm_tnc2emu=dict(radio_port=1, mycalls=['MD1TNC']))
        root = tk.Tk()
        try:
            win = MagicMock()
            win.get_popt_handler.return_value.port_manager.get_all_ports_f_cfg.return_value = {}
            win.get_popt_handler.return_value.port_manager.get_multi_ch_master_ports.return_value = {}
            win.get_popt_handler.return_value.port_manager.get_dualPort_primary_PH.return_value = None
            note = ttk.Notebook(root)
            tab = PortSetTab(win, cfg, note, 9)
            self.assertIsNotNone(tab._tnc2emu_view)
            tab._tnc2emu_view._vars['channels'].set('6')
            with unittest.mock.patch.object(PortSetTab, '_save_cfg_to_poptCFG'):
                self.assertTrue(tab.set_vars_to_cfg(), tab.errors)
            self.assertEqual(tab.port_setting['parm_tnc2emu']['channels'], 6)
            self.assertEqual(POPT_CFG.get_stat_CFG_fm_call('MD1TNC')['stat_parm_cli'], 'TNC')
            self.assertIn('MD1TNC', POPT_CFG.get_stationCalls_fm_port(1))
        finally:
            root.destroy()
            POPT_CFG.del_port_CFG_fm_id(1)


if __name__ == '__main__':
    unittest.main()
