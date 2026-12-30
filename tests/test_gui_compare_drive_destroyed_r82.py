"""
KOORDINATION>TESTWACHE-182 (R82): the P176 driver (gui_compare/drive.py) must not hang when a window is destroyed in
the middle of a case. Before: win.title() on the dead window raised in the after callback, the steps stopped, the
other side hung and every later case failed as a chain (24 follow-up errors after window:dw_all_hints). Now the
case is written with its own error and the next case runs. A real Tk root, a fake GUI, a fake opener: case 1
opens a Toplevel that destroys itself shortly after opening, case 2 a plain one.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import tkinter as tk
    _r = tk.Tk()
    _r.update_idletasks()   # R83 Mac segfault: a root destroyed before its first idle round leaves Tk 9 aqua's
    _r.destroy()            # showRootWindow behind; the next update() of another root ran it on NULL (rc 139)
    HAVE_TK = True
except Exception:       # noqa: BLE001 - no display
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, 'needs a display')
class TestDestroyedMidCase(unittest.TestCase):
    def setUp(self):
        from gui_compare import drive
        self.drive = drive
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out, True)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(lambda: self.root.destroy() if drive._alive(self.root) else None)
        self.gui = mock.Mock(main_win=self.root)
        for name, value in (('SETTLE_MIN_S', 0.2), ('SETTLE_MAX_S', 3.0), ('TAKE_S', 0.1)):
            p = mock.patch.object(drive, name, value)
            p.start()
            self.addCleanup(p.stop)
        import logging
        log = logging.getLogger('PoPT')
        handlers = list(log.handlers)
        self.addCleanup(lambda: [log.removeHandler(h) for h in list(log.handlers) if h not in handlers])

    def _opener(self, key):
        def open_gone(gui):
            w = tk.Toplevel(self.root)
            w.title('gone')
            tk.Label(w, text='x').pack()
            self.root.after(150, w.destroy)        # dies after the first take, before the case is written
            return w

        def open_plain(gui):
            w = tk.Toplevel(self.root)
            w.title('plain')
            tk.Label(w, text='y').pack()
            return w
        return ({'window:gone': open_gone, 'window:plain': open_plain}[key], None)

    def _run(self, keys, title_fails=False):
        done = []
        with mock.patch.object(self.drive, 'opener', self._opener):
            d = self.drive.Drive(self.gui, 'local', self.out, keys, lambda: done.append(1))
            if title_fails:   # the exact failure of TW-182: title() on a window that is gone
                orig = self.drive._alive
                with mock.patch.object(self.drive, '_alive', side_effect=lambda w: orig(w) or str(w) != '.'):
                    self._loop(d, done)
            else:
                self._loop(d, done)
        return d, done

    def _loop(self, d, done):
        self.root.after(10, d._next)
        import time
        t = time.monotonic()
        while not done and time.monotonic() - t < 20:
            self.root.update()
            time.sleep(0.01)

    def _take(self, key):
        with open(os.path.join(self.out, 'local', key.replace(':', '_') + '.json'), encoding='utf-8') as fh:
            return json.load(fh)

    def test_chain_goes_on_and_the_case_has_its_own_error(self):
        d, done = self._run(['window:gone', 'window:plain'])
        self.assertEqual(done, [1], 'the steps stopped after the destroyed window')
        gone = self._take('window:gone')
        self.assertTrue(any('destroyed' in e or 'settle' in e for e in gone.get('errors', [])), gone)
        self.assertEqual(gone.get('title'), '')
        plain = self._take('window:plain')
        self.assertEqual(plain.get('title'), 'plain')
        self.assertFalse(plain.get('errors'), plain)          # no chain: the next case is clean

    def test_title_on_a_dead_window_is_caught(self):
        # _alive lies (says alive): title() on the destroyed window raises TclError inside the take - before
        # TW-182 that stopped the chain; now it is the case's settle error
        d, done = self._run(['window:gone', 'window:plain'], title_fails=True)
        self.assertEqual(done, [1], 'the steps stopped after the TclError')
        gone = self._take('window:gone')
        self.assertTrue(gone.get('settle_error') or gone.get('errors'), gone)
        self.assertEqual(self._take('window:plain').get('title'), 'plain')


if __name__ == '__main__':
    unittest.main()
