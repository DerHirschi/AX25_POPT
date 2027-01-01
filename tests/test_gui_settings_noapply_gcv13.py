import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-323 (GCV-13/14, Testwache 31.12.): OK in the settings window without any input wrote in the core.
- GCV-13, Settings > Port: model.collect() normalizes (AXIP: timer baud 115200, KISS from the type); a stored AXIP
  port with baud 1200 and KISS on was rewritten by every OK - and then restarted (port.apply_cfg reinit). The tab
  writes now only the keys the user's input changed, and nothing at all (no reinit) without input.
- GCV-14, Settings > Stations: an OK wrote the factory digi entry of a stored station and sent stat.texts_save
  with every text (empty ones as new files) and a delete of the unknown-station text the station never had. Only a
  text that differs from the one read goes now, a delete only for a file the station has; the digi entry only for
  a new or renamed station.
Counter-checks: input on one field writes exactly that field; a real delete and a new station still go.
Needs a display (xvfb-run -a). Invented calls, documentation addresses."""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from test_gui_port_settings_scroll import _Tk
from test_direwolf_port_settings import port_cfg
from tests.display_ok import display_ok

CALL = 'MD5NOA'


class TestPortTab(_Tk):
    """ GCV-13 """
    def cfg(self, typ):
        cfg = port_cfg(1, 'AXIP', ('192.0.2.10', 10093))
        cfg.update(parm_baud=1200, parm_kiss_is_on=True)      # as getNew_port_cfg leaves a seeded AXIP port
        return cfg

    def _tab(self):
        from cfg.popt_config import POPT_CFG
        tab = self.tab_in(self.window(1064, 570), 'AXIP')
        spy = patch.object(POPT_CFG, 'set_port_CFG_fm_id', wraps=POPT_CFG.set_port_CFG_fm_id)
        setter = spy.start()
        self.addCleanup(spy.stop)
        return tab, setter, POPT_CFG

    def test_ok_without_input_writes_nothing_and_applies_nothing(self):
        tab, setter, popt_cfg = self._tab()
        before = dict(popt_cfg._config['port_cfgs'][1])
        self.assertIs(tab.set_vars_to_cfg(), True)
        setter.assert_not_called()
        self.assertFalse(tab.need_reinit())
        self.assertEqual(before, popt_cfg._config['port_cfgs'][1])
        self.assertEqual((before['parm_baud'], before['parm_kiss_is_on']), (1200, True))

    def test_a_key_typed_that_left_the_value_is_no_change(self):
        tab, setter, _cfg = self._tab()
        tab.set_need_reinit()               # <KeyRelease> in a field
        self.assertIs(tab.set_vars_to_cfg(), True)
        setter.assert_not_called()
        self.assertFalse(tab.need_reinit())

    def test_input_writes_only_the_changed_field(self):
        """ counter-check: the name typed goes, the normalized baud / KISS of the stored port stay """
        tab, setter, popt_cfg = self._tab()
        tab._name_var.set('NOAPL')
        self.assertIs(tab.set_vars_to_cfg(), True)
        setter.assert_called_once()
        saved = popt_cfg._config['port_cfgs'][1]
        self.assertEqual(saved['parm_PortName'], 'NOAPL')
        self.assertEqual((saved['parm_baud'], saved['parm_kiss_is_on']), (1200, True))
        self.assertTrue(tab.need_reinit())

    def test_second_ok_compares_against_the_saved_state(self):
        tab, setter, _cfg = self._tab()
        tab._name_var.set('NOAPL')
        tab.set_vars_to_cfg()
        setter.reset_mock()
        tab._need_reinit = False            # the window applies and builds again after an OK
        self.assertIs(tab.set_vars_to_cfg(), True)
        setter.assert_not_called()

    def test_a_dialog_that_wrote_the_port_counts(self):
        """ the KISS dialog writes port_setting directly: that is input too """
        tab, setter, _cfg = self._tab()
        tab.port_setting['parm_kiss_txd'] = 77
        self.assertTrue(tab.user_changed())

    def test_new_port_always_counts_as_changed(self):
        tab, _setter, _cfg = self._tab()
        tab._is_new = True
        self.assertTrue(tab.user_changed())


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestStationTab(unittest.TestCase):
    """ GCV-14 """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        folder = os.path.join(tmp, 'u', CALL)
        os.makedirs(folder)
        for name, text in ((CALL + '.ctx', 'Hallo'), (CALL + '.btx', '73'), (CALL + '.utx', 'Wer bist du?')):
            with open(os.path.join(folder, name), 'w', encoding='utf-8') as fh:
                fh.write(text)
        from settings_fake import station_texts_over_core
        station_texts_over_core(self, tmp, [CALL])
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiStationSettings import StatSetTab
        self.sent = []
        self.digi = patch.object(POPT_CFG, 'set_digi_CFG_f_call').start()
        for p in (patch('gui.settings.guiStationSettings.POPT_CFG.get_guiCFG_language', return_value=0),
                  patch.object(POPT_CFG, 'set_stat_CFG_fm_conf', return_value=True),
                  patch.object(StatSetTab, '_send_texts',
                               lambda tab, _tx, call: self.sent.append((dict(tab._writes), list(tab._deletes))))):
            p.start()
        self.addCleanup(patch.stopall)
        self.root.style_name = 'default'

    def _tab(self, call=CALL):
        from gui.settings.guiStationSettings import StatSetTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        return StatSetTab({'stat_parm_Call': call, 'stat_parm_cli': 'NODE'}, nb, self.root)

    def test_ok_without_input_sends_no_text_and_no_digi_entry(self):
        tab = self._tab()
        tab.set_vars_to_cfg()
        self.assertEqual(self.sent, [({}, [])])
        self.digi.assert_not_called()

    def test_a_changed_text_goes_alone(self):
        """ counter-check: the text typed goes, the others not """
        tab = self._tab()
        tab._c_text_ent.insert(tk.END, ' Welt')
        tab.set_vars_to_cfg()
        self.assertEqual(self.sent, [({CALL + '.ctx': 'Hallo Welt'}, [])])

    def test_a_cleared_text_the_station_has_is_deleted(self):
        tab = self._tab()
        tab._unknown_text_ent.delete('1.0', tk.END)
        tab.set_vars_to_cfg()
        self.assertEqual(self.sent, [({}, [CALL + '.utx'])])

    def test_no_delete_of_a_text_that_was_not_read(self):
        """ never derived from missing data: the core gave no texts - nothing to delete """
        tab = self._tab()
        tab._texts = {}
        tab._unknown_text_ent.delete('1.0', tk.END)
        tab._delete_file(CALL + '.utx')
        self.assertEqual(tab._deletes, [])

    def test_new_station_gets_its_digi_entry(self):
        tab = self._tab('MD6NEW')
        tab.call_var.set('MD6NEW')
        tab.set_vars_to_cfg()
        self.digi.assert_called_once()
        self.assertEqual(self.digi.call_args[0][0], 'MD6NEW')


if __name__ == '__main__':
    unittest.main()
