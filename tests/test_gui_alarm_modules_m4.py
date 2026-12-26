"""
N131 M4 a: AlarmIconFrame.show_module_icons - the alarm bar icons of hidden GUI modules leave the bar, the others keep
their order; shown again they come back in place. Only the view: the icon states (alarms, blinking) are untouched,
bell / beacon / DX are 'term' and always stay.
"""
import types
import unittest

from gui import gui_modules as gm

TERM = gm.make_cfg(gm.PROFILES['term'])


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class TestAlarmIcons(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        from gui.gui_classes.guiCL_status_icons import StatusFrame
        from gui.guiMain.frames import guiMain_AlarmFrame as af
        self.af = af
        self.bar = StatusFrame(tk.Frame(self.root), status_frame_cfg=af.STATUS_FRM_CFG)
        self.alarms = types.SimpleNamespace(_status_frame=self.bar)

    def shown(self):
        tab = self.bar.icon_tab
        by_widget = {str(icon.icon): name for name, icon in tab.items()}
        parent = next(iter(tab.values())).icon.master
        return [by_widget[str(w)] for w in parent.pack_slaves() if str(w) in by_widget]

    def show(self, off):
        self.af.AlarmIconFrame.show_module_icons(self.alarms, off)

    def test_term_hides_module_icons_and_back(self):
        everything = self.shown()
        self.assertEqual(everything, list(self.af.STATUS_FRM_CFG['icon_cfg']))
        self.show(gm.off_keys('alarm', TERM))
        left = self.shown()
        for name in ('bell', 'beacon', 'dx_alarm', 'conn_block', 'diesel'):
            self.assertIn(name, left)                       # 'term': always on
        for name in ('new_mail', 'tracer', 'web', 'security', 'router'):
            self.assertNotIn(name, left)
        self.assertEqual(left, [n for n in everything if n in left])     # order kept
        self.show(frozenset())
        self.assertEqual(self.shown(), everything)          # back in place

    def test_state_untouched(self):
        self.bar.set_icon_alarm_state('new_mail', True)
        self.show(gm.off_keys('alarm', TERM))
        self.assertTrue(self.bar.get_icon_alarm_state('new_mail'))    # the alarm goes on, only unseen
        self.show(frozenset())
        self.assertTrue(self.bar.get_icon_alarm_state('new_mail'))

    def test_called_twice_is_stable(self):
        off = gm.off_keys('alarm', TERM)
        self.show(off)
        first = self.shown()
        self.show(off)
        self.assertEqual(self.shown(), first)


if __name__ == '__main__':
    unittest.main()
