"""
R83 Mac segfault (KOORDINATION, TESTWACHE-392: test_gui_compare_drive_destroyed_r82 3 of 3 rc 139; crash reports
of the Mac): Tk 9.0 aqua schedules an idle handler (showRootWindow) when a root is made. A root destroyed before
its first idle round leaves it behind; the next update() - of another root in the same process - runs it and
dereferences NULL (Thread 0: Tk_UpdateObjCmd > Tcl_DoOneEvent > TclServiceIdle > showRootWindow). Proven on the
Mac: Tk(); destroy(); Tk(); update() crashes, with update_idletasks() before the destroy it does not.

  * the way that crashed, with the event round: a second root's update() goes on (on the Mac before the fix: rc
    139 here; Linux/Windows never crashed)
  * no 'Tk().destroy()' and no root of PoPT's own start paths (wizard error path, the start error boxes) is
    destroyed without update_idletasks() before it
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
try:
    import tkinter as tk
    _probe = tk.Tk()
    _probe.update_idletasks()       # the rule itself
    _probe.destroy()
    HAVE_TK = True
except Exception:       # noqa: BLE001 - no display
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, 'needs a display')
class TestSecondRootAfterAnUnusedOne(unittest.TestCase):
    def test_update_of_the_next_root_goes_on(self):
        first = tk.Tk()
        first.withdraw()
        first.update_idletasks()
        first.destroy()
        second = tk.Tk()
        second.withdraw()
        self.addCleanup(second.destroy)
        for _ in range(20):
            second.update()
        self.assertTrue(second.winfo_exists())


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


class TestSources(unittest.TestCase):
    PATHS = {   # a root that may be destroyed before an event round, and the line that destroys it
        'gui/wizard/tk_wizard.py': 'self.win.destroy()',
        'PoPT.py': 'root.destroy()',
        'core/frozen_workdir.py': 'root.destroy()',
        'gui/remote_connect/remote_start.py': None,
    }

    def test_no_bare_tk_destroy(self):
        bad = []
        for folder in ('', 'gui', 'core', 'cli', 'tests'):
            base = os.path.join(ROOT, folder)
            names = os.listdir(base) if not folder else None
            walk = [(base, [], names)] if names is not None else os.walk(base)
            for dirpath, _dirs, files in walk:
                for name in files:
                    if not name.endswith('.py'):
                        continue
                    path = os.path.join(dirpath, name)
                    if os.path.samefile(path, __file__):
                        continue
                    with open(path, encoding='utf-8', errors='replace') as fh:
                        for n, line in enumerate(fh, 1):
                            if re.search(r'Tk\(\)\.destroy\(\)', line):
                                bad.append(f'{os.path.relpath(path, ROOT)}:{n}')
        self.assertEqual(bad, [])

    def test_start_paths_have_the_event_round(self):
        for rel in self.PATHS:
            src = _read(rel)
            self.assertIn('update_idletasks()', src, rel)
            self.assertIn('showRootWindow', src, rel)

    def test_wizard_error_path(self):
        src = _read('gui/wizard/tk_wizard.py')
        part = src[src.index('review R17b S2'):]
        part = part[:part.index('raise')]
        self.assertLess(part.index('update_idletasks()'), part.index('self.win.destroy()'))


if __name__ == '__main__':
    unittest.main()
