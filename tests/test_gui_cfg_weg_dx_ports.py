"""Gap audit r53 (KOORDINATION>GUI-2-66 point 8): the DX mode window stores the chosen ports (dx_mode_cfg.ports,
schema cfg/schema/dx_mode.py) - a click on a radio port sends dx.set_cfg({'ports': [...]}) at once; none chosen
stores [] (= the port of the last DX alarm). Round trip through the real normalization (cfg/dx_mode_cfg) and
back into a new window; non-radio ports never stored; refused: said, nothing claimed. Fit: test_dx_mode_auto_b8."""
import cli  # noqa: F401  (import order: avoids circular imports)
import gc
import unittest

from cfg.dx_mode_cfg import normalize_dx_mode_cfg
from test_dx_mode_auto_b8 import SettableDx, TestWindow


class NormalizingDx(SettableDx):
    """ SettableDx whose setter normalizes like core/dx_mode.DxMode.set_cfg (cfg/dx_mode_cfg) """

    def set_cfg(self, changes, by='hand', save=True):
        self.sets.append((dict(changes), by))
        if not self.refuse:
            self.conf = normalize_dx_mode_cfg(dict(self.conf, **changes))
        return dict(self.conf)


class DxPortsTest(unittest.TestCase):
    open = TestWindow.open              # the window with the facade fake, not TestWindow's tests
    tearDown = TestWindow.tearDown

    def reopen(self, dx):
        self.win.destroy_win()
        self.root.destroy()
        del self.win
        gc.collect()
        return self.open(dx)

    def test_click_stores_and_comes_back(self):
        dx = NormalizingDx()
        win = self.open(dx)
        self.assertEqual([v.get() for v, _r in win._port_vars.values()], [False, False])
        win._port_vars[2][0].set(True)
        win._set_ports()
        win._port_vars[1][0].set(True)
        win._set_ports()
        self.assertEqual(self.ui.calls_named('dx.set_cfg'), [{'changes': {'ports': [2]}},
                                                             {'changes': {'ports': [1, 2]}}])
        win._poll()
        self.assertEqual(dx.conf['ports'], [1, 2])
        self.assertIn('1', win._msg.get())
        self.assertNotEqual(win._msg.get(), win._getTabStr('dx_ports_failed'))
        win = self.reopen(dx)                                                  # a new window shows them
        self.assertEqual({p: v.get() for p, (v, _r) in win._port_vars.items()}, {1: True, 2: True})
        win._port_vars[1][0].set(False)
        win._port_vars[2][0].set(False)
        win._set_ports()
        win._poll()
        self.assertEqual(dx.conf['ports'], [])                                 # none: last DX alarm's port
        self.assertEqual(win._msg.get(), win._getTabStr('dx_ports_saved_none'))

    def test_checkbox_command_and_bad_ports(self):
        dx = NormalizingDx()
        win = self.open(dx)
        # the check box itself stores (its command)
        boxes = [w for w in win.winfo_children()[0].winfo_children()[1].winfo_children()]
        boxes[0].invoke()
        win._poll()
        self.assertEqual(dx.conf['ports'], [1])
        self.assertEqual(normalize_dx_mode_cfg({'ports': [1, 'x', -3, 1]})['ports'], [1])   # schema limits

    def test_refused(self):
        dx = NormalizingDx()
        dx.refuse = True
        win = self.open(dx)
        win._port_vars[1][0].set(True)
        win._set_ports()
        win._poll()
        self.assertEqual(win._msg.get(), win._getTabStr('dx_ports_failed'))
        self.assertEqual(dx.conf['ports'], [])

    def test_without_dx_mode_nothing_sent(self):
        win = self.open(None)
        win._set_ports()
        self.assertEqual(self.ui.calls_named('dx.set_cfg'), [])


if __name__ == '__main__':
    unittest.main()
