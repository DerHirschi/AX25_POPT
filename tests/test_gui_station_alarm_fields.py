import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""U5 (gap audit R42): station alarm R41 S3 in the MH window (tab DX alarm). 'rarely heard' is on by default and
was not switchable here; now check boxes, spin boxes and the pattern lists go through MyHeard.set_alarm_cfg.
Against a real MHList (ax25MHList.set_alarm_cfg), POPT_CFG patched; invented calls only (MD<n>xxx)."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from tests.display_ok import display_ok


def _mh():
    from ax25.ax25_util.ax25MHList import MHList
    mh = MHList.__new__(MHList)
    for key, value in (('parm_new_call_alarm', False), ('parm_distance_alarm', 50), ('parm_lastseen_alarm', 30),
                       ('parm_alarm_ports', []), ('parm_alarm_auto_reset_min', 10),
                       ('parm_distance_direct_only', True), ('parm_rare_alarm', True), ('parm_rare_days', 2),
                       ('parm_rare_window', 30), ('parm_unknown_alarm', False), ('alarm_white', []),
                       ('alarm_black', []), ('parm_alarm_per_call_h', 6), ('parm_alarm_flood_h', 20)):
        setattr(mh, key, value)
    mh.station_alarm = None
    mh._own_base_calls = lambda: frozenset()             # a method in MHList
    mh._downtime_sec = 0.0
    return mh


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStationAlarmFields(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.mh = _mh()
        self.stored = {}
        cfg = mock.MagicMock()
        cfg.get_CFG_MH.side_effect = lambda: dict(self.stored)
        cfg.set_CFG_MH.side_effect = lambda data: self.stored.update(data)
        patcher = mock.patch('ax25.ax25_util.ax25MHList.POPT_CFG', cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.root.destroy)

    def build(self, tr=lambda key: key):
        from gui.guiMH.station_alarm_fields import StationAlarmFields
        frame = ttk.Frame(self.root)
        frame.pack()
        binds = []
        fields = StationAlarmFields(frame, tr, lambda: self.mh, self.mh.set_alarm_cfg,
                                    lambda spin, fnc: binds.append(fnc))
        return frame, fields

    def test_shows_the_settings(self):
        _f, fields = self.build()
        self.assertTrue(fields.supported)
        self.assertTrue(fields.vars['parm_rare_alarm'].get())          # factory: on
        self.assertEqual(fields.vars['parm_rare_window'].get(), '30')

    def test_rare_alarm_can_be_switched_off(self):
        _f, fields = self.build()
        fields.vars['parm_rare_alarm'].set(False)
        fields._set('parm_rare_alarm', False)
        self.assertFalse(self.mh.parm_rare_alarm)
        self.assertFalse(self.stored['parm_rare_alarm'])                # stored in the MH config

    def test_spin_values_only_in_range(self):
        _f, fields = self.build()
        fields.vars['parm_rare_window'].set('3')                         # on the way to 30: not applied
        fields._set_int('parm_rare_window', 7, 62)
        self.assertEqual(self.mh.parm_rare_window, 30)
        fields.vars['parm_rare_window'].set('45')
        fields._set_int('parm_rare_window', 7, 62)
        self.assertEqual(self.mh.parm_rare_window, 45)
        fields.vars['parm_alarm_flood_h'].set('5')
        fields._set_int('parm_alarm_flood_h', 1, 1000)
        self.assertEqual(self.mh.parm_alarm_flood_h, 5)

    def test_pattern_lists(self):
        _f, fields = self.build()
        fields.vars['alarm_white'].set('md1aaa, MD2*  md3ccc-5')
        fields._set_list('alarm_white')
        self.assertEqual(self.mh.alarm_white, ['MD1AAA', 'MD2*', 'MD3CCC-5'])
        self.assertEqual(fields.vars['alarm_white'].get(), 'MD1AAA, MD2*, MD3CCC-5')
        fields.vars['alarm_white'].set('')
        fields._set_list('alarm_white')
        self.assertEqual(self.mh.alarm_white, [])

    def test_old_core_fields_disabled(self):
        for key in ('parm_rare_alarm', 'alarm_black'):
            delattr(self.mh, key)
        _f, fields = self.build()
        self.assertFalse(fields.supported)

    def test_rows_fit_at_1280_in_every_language(self):
        from gui.gui_classes import guiCL_fit
        import tkinter.font as tkfont
        from fnc.str_fnc import get_strTab
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        too_wide = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in range(len(LANG_IND)):
                frame, _fields = self.build(lambda key, la=lang: get_strTab(key, la))
                self.root.update_idletasks()
                width = max(c.winfo_reqwidth() for c in frame.winfo_children())
                if width > 1280 - 2 * 30 - 40:                          # MH window padx 30 on both sides
                    too_wide.append((lang, width))
                frame.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(too_wide, [])


if __name__ == '__main__':
    unittest.main()
