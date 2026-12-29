"""Gap audit U7-1 (DEV-Testwache/berichte/LUECKEN_AUDIT_U7_r43.md; DEV-AX25 AX25>GUI-2-4), DEV-GUI-2:
the port type 6PACK can be chosen in the port settings. It is a kind of its own ('sixpack'): device and baud like
KISSSER, KISS button, but no 'serial' group (the driver sets no RTS/DTR/XON-XOFF) and no multiport master/slave.
Baud must be > 0. In the KISS window only TXD, PERS, SLOT and full duplex are usable; the stored other values stay.
Invented values, test port numbers from 10093."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_port_cfg
from gui.settings.port_settings import model
from tests.display_ok import display_ok

SIX = '6PACK'


class TestSixpackModel(unittest.TestCase):
    def test_a_kind_of_its_own(self):
        self.assertEqual(model.kind_of(SIX), 'sixpack')
        self.assertNotEqual(model.kind_of(SIX), 'none')

    def test_groups_device_baud_kiss_but_no_serial_lines(self):
        groups = model.groups_of(SIX)
        self.assertTrue({'conn', 'param2', 'kiss', 'ax25'} <= groups, groups)
        self.assertNotIn('serial', groups)
        self.assertNotIn('serial_lines', groups)
        self.assertEqual(model.PARAM_LABELS['sixpack'], model.PARAM_LABELS['serial'])
        self.assertTrue(model.kiss_button_enabled(SIX))

    def test_device_restart_but_no_serial_lines(self):
        """ the driver restarts the device after a loss (DeviceReopenMixin, AX25 926683ab6): fields
            'restart device' and backoff like KISS serial; no DTR/RTS lines and no TNC probe (not KISS) """
        from gui.settings.port_settings import device_model
        groups = model.groups_of(SIX)
        self.assertIn(device_model.GROUP_DEVICE, groups)
        self.assertNotIn(device_model.GROUP_LINES, groups)
        self.assertNotIn(device_model.GROUP_TNC, groups)
        cfg = getNew_port_cfg()
        cfg.update(parm_PortTyp=SIX)
        form = model.form_from_cfg(cfg)
        form.update(param1='/dev/ttyUSB0', param2='9600')
        form['device'] = dict(form['device'], dev_reconnect=False, dev_backoff='20')
        new, errors = model.collect(cfg, form)
        self.assertEqual([e for e in errors if e[0] in ('dev_reconnect', 'dev_backoff')], [])
        self.assertEqual((new['parm_dev_reconnect'], new['parm_dev_backoff_max']), (False, 20))

    def test_choosable_and_no_multiport(self):
        from ax25.ax25_ports import AX25DeviceTAB
        from cfg.constant import MULTI_CH_TNC_DEV
        self.assertIn(SIX, model.type_choices(list(AX25DeviceTAB.keys())))
        self.assertNotIn(SIX, MULTI_CH_TNC_DEV)

    def test_start_values_device_and_baud(self):
        cfg = getNew_port_cfg()
        cfg.update(parm_PortTyp=SIX, parm_PortParm=('/dev/ttyUSB0', 19200))
        form = model.form_from_cfg(cfg)
        self.assertEqual((form['choice'], form['param1'], form['param2']), (SIX, '/dev/ttyUSB0', '19200'))
        cfg['parm_PortParm'] = ('', 0)
        self.assertEqual(model.form_from_cfg(cfg, 'linux')['param1'], '/dev/ttyS1')

    def _collect(self, baud):
        cfg = getNew_port_cfg()
        cfg.update(parm_PortTyp=SIX)
        form = model.form_from_cfg(cfg)
        form.update(param1='/dev/ttyUSB0', param2=baud)
        return model.collect(cfg, form)

    def test_saved_as_device_and_baud(self):
        new, errors = self._collect('9600')
        self.assertEqual([e for e in errors if e[0] == 'param2'], [])
        self.assertEqual((new['parm_PortTyp'], new['parm_PortParm']), (SIX, ('/dev/ttyUSB0', 9600)))

    def test_baud_must_be_above_zero(self):
        for baud, key in (('0', 'tn_err_range'), ('', 'tn_err_range'), ('-5', 'tn_err_range'),
                          ('fast', 'tn_err_number')):
            _new, errors = self._collect(baud)
            self.assertEqual([e[1] for e in errors if e[0] == 'param2'], [key], baud)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestSixpackKissWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.root.style = None
        self.root.style_name = 'default'
        from cfg.popt_config import POPT_CFG
        for p in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1),
                  mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value={})):
            p.start()
            self.addCleanup(p.stop)

    def _win(self, typ, **cfg_kw):
        from gui.settings.guiKISS_Settings import GuiKissSettings
        cfg = getNew_port_cfg()
        cfg.update(parm_PortTyp=typ, parm_PortNr=1, **cfg_kw)
        tab = SimpleNamespace(port_setting=cfg, _type_var=tk.StringVar(self.root, value=typ), _src=None,
                              is_multiport_master=lambda: typ in ('KISSSER',), get_multiport_master=lambda: -1)
        win = GuiKissSettings(self.root, tab)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update_idletasks()
        return win, cfg

    @staticmethod
    def _state(widget):
        return str(widget.cget('state'))

    def test_only_the_used_values_are_open(self):
        win, _cfg = self._win(SIX, parm_set_kiss_param=False)
        for name in ('_kiss_init_chk', '_kiss_end_chk', '_kiss_param_chk', '_kiss_emu_chk', '_tail_ent',
                     '_channel_box', '_multi_port_ent', '_smack_box'):
            self.assertEqual(self._state(getattr(win, name)), 'disabled', name)
        open_items = [w for w in win._kiss_param_Gui_items if w is not win._tail_ent]
        self.assertEqual(len(open_items), 4)                    # TXD, PERS, SLOT, full duplex
        self.assertEqual({self._state(w) for w in open_items}, {'normal'})
        self.assertEqual({self._state(el[3]) for el in win._start_cmd_vars + win._end_cmd_vars}, {'disabled'})

    def test_ok_keeps_the_unused_values(self):
        win, cfg = self._win(SIX, parm_kiss_Tail=7, parm_kiss_smack='on', parm_kiss_multi_ch=False)
        win._kiss_txd_var.set('40')
        win._ok_btn_click()
        self.assertEqual((cfg['parm_kiss_TXD'], cfg['parm_kiss_Tail'], cfg['parm_kiss_smack'],
                          cfg['parm_kiss_multi_ch'], cfg['parm_kiss_channel']), (40, 7, 'on', False, 0))

    def test_kiss_serial_is_unchanged(self):
        """ counter-check: a KISSSER port with KISS parameters has tail and SMACK as before """
        win, _cfg = self._win('KISSSER', parm_set_kiss_param=True)
        self.assertEqual(self._state(win._tail_ent), 'normal')
        self.assertEqual(self._state(win._smack_box), 'readonly')
        self.assertNotEqual(self._state(win._kiss_param_chk), 'disabled')


if __name__ == '__main__':
    unittest.main()
