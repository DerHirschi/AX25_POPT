"""
Gap audit A8-A11 (KOORDINATION>PRP-39/-40): PRP over UI has no service yet (OPT 40) and objects (OPT 41/42)
stay off until R43. The settings section must not offer switches that then drop every frame quietly: while the
switch is off every input is greyed out and the hint row says 'comes with R43'. Stored values are kept as they are.
R72: the datagrams are open (remote GPIO); the object part stays greyed out with its own hint (A8-A10).
Needs DISPLAY (xvfb-run).
"""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from cfg.string_tab import STR_TABLE
from gui.settings import prp_ui_section
from prp.prp_ui.ui_sig import UISigStore


class TextTest(unittest.TestCase):
    def test_all_languages(self):
        texts = STR_TABLE['prp_ui_r43']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(texts))
        self.assertTrue(all('R43' in t for t in texts))
        texts = STR_TABLE['prp_ui_obj_closed']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(texts))


class SectionTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def _section(self):
        store = UISigStore(os.path.join(self.dir, 'keys.json'))
        return prp_ui_section.PRPUISection(self.root, lambda k: STR_TABLE[k][0], own_calls=['MD1ABC'], store=store)

    @staticmethod
    def _inputs(widget):
        out = []
        for w in widget.winfo_children():
            if isinstance(w, (ttk.Checkbutton, ttk.Entry, ttk.Button)):
                out.append(w)
            out.extend(SectionTest._inputs(w))
        return out

    def test_greyed_out_with_hint(self):
        with mock.patch.object(prp_ui_section, 'AVAILABLE', False):
            sec = self._section()
        inputs = self._inputs(sec)
        self.assertGreaterEqual(len(inputs), 8)         # switch, mode, own, peer, key, 3 buttons
        self.assertTrue(all(w.instate(['disabled']) for w in inputs))
        self.assertEqual(sec.hint.cget('text'), STR_TABLE['prp_ui_r43'][0])

    def test_stored_values_kept(self):
        sec = self._section()
        sec.load({'ui_enabled': True, 'ui_mode': 'passive'})
        cfg = {'ui_enabled': True, 'ui_mode': 'passive'}
        sec.save_into(cfg)
        self.assertEqual(cfg, {'ui_enabled': True, 'ui_mode': 'passive'})

    def test_r72_datagrams_open_objects_closed(self):
        self.assertTrue(prp_ui_section.AVAILABLE)
        self.assertFalse(prp_ui_section.OBJ_AVAILABLE)
        sec = self._section()
        off = [w for w in self._inputs(sec) if w.instate(['disabled'])]
        self.assertEqual(len(off), 4)                   # objects on, passive, object mode, broadcast senders
        self.assertIn(str(sec.obj_enabled_var), [str(w.cget('variable')) for w in off
                                                 if isinstance(w, ttk.Checkbutton)])
        self.assertEqual(sec.hint.cget('text'), STR_TABLE['prp_ui_hint'][0])
        labels = [w.cget('text') for w in self._all(sec) if isinstance(w, ttk.Label)]
        self.assertIn(STR_TABLE['prp_ui_obj_closed'][0], labels)

    def test_r83_f7_closed_note_never_widens_its_box(self):
        """ R83 F7 (Mac aqua +10 %, PT): the note wraps in the room right of the mode, at least the width of the
        switches and the mode above it - in every language it never widens the section (one line it made the page
        18 px too wide) """
        for lang in range(11):
            with self.subTest(lang=lang):
                store = UISigStore(os.path.join(self.dir, f'keys{lang}.json'))
                sec = prp_ui_section.PRPUISection(self.root, lambda k, i=lang: STR_TABLE[k][i], own_calls=['MD1ABC'],
                                                  store=store)
                sec.update_idletasks()
                note = [w for w in self._all(sec) if isinstance(w, ttk.Label)
                        and w.cget('text') == STR_TABLE['prp_ui_obj_closed'][lang]][0]
                box = sec.nametowidget(note.winfo_parent())
                wrap = int(str(note.cget('wraplength')))
                self.assertLessEqual(note.winfo_reqwidth(), wrap + 4)
                width = sec.winfo_reqwidth()
                note.grid_remove()
                sec.update_idletasks()
                self.assertLessEqual(width, sec.winfo_reqwidth() + 1)          # the note widens nothing
                self.assertGreaterEqual(wrap, min(box.winfo_reqwidth(), prp_ui_section.CLOSED_WRAP))
                sec.destroy()

    @staticmethod
    def _all(widget):
        out = []
        for w in widget.winfo_children():
            out.append(w)
            out.extend(SectionTest._all(w))
        return out

    def test_counter_check_available(self):
        """ both switches open: the inputs work and the normal hint is back """
        with mock.patch.object(prp_ui_section, 'AVAILABLE', True), \
                mock.patch.object(prp_ui_section, 'OBJ_AVAILABLE', True):
            sec = self._section()
        self.assertFalse(any(w.instate(['disabled']) for w in self._inputs(sec) if not isinstance(w, ttk.Combobox)))
        self.assertEqual(sec.hint.cget('text'), STR_TABLE['prp_ui_hint'][0])


if __name__ == '__main__':
    unittest.main()
