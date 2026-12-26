"""R66 (gap audit GUI-2, KOORDINATION): the footer dialog also switches pms_footer.machine (machine line, E2), .bl
(bulletins, E4) and .auto (automatic mails) - spec doc/protokolle/bbs_mail_fusszeile.md 6.1. Before, only on,
full_version and extra had a way to be set. Same save path as on / full_version (FooterArea.save, cfg.set at OK);
a form without the switches keeps them (the tab's line). Labels in 11 languages; keyboard: Tab reaches each
switch, space toggles it. Counter checks: Cancel writes nothing, an unchanged OK sends nothing. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest

from bbs import bbs_mail_footer as mf
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import footer_model as fm

import test_bbs_settings_footer_r65 as _r65

ON = _r65.ON
NEW = ('machine', 'bl', 'auto')


class TestModel(unittest.TestCase):
    def test_form_has_the_switches(self):
        self.assertEqual({k: fm.form_from_cfg(ON)[k] for k in NEW}, {'machine': True, 'bl': False, 'auto': True})
        self.assertEqual(fm.FIELDS, ('on', 'full_version', 'machine', 'bl', 'auto', 'extra'))

    def test_collect_sets_each_switch(self):
        for key in NEW:
            with self.subTest(key=key):
                form = dict(fm.form_from_cfg(ON))
                form[key] = not ON[key]
                new, errors = fm.collect(ON, form)
                self.assertEqual(errors, [])
                self.assertEqual(new, dict(ON, **{key: not ON[key]}))

    def test_form_without_them_keeps_them(self):
        """ the tab's line saves only on: machine / bl / auto stay as they are """
        cfg = dict(ON, machine=False, bl=True, auto=False)
        new = fm.collect(cfg, {'on': False, 'extra': ''})[0]
        self.assertEqual({k: new[k] for k in NEW}, {'machine': False, 'bl': True, 'auto': False})

    def test_machine_off_takes_the_line_out_of_the_preview(self):
        info = _r65.INFO
        with_line = fm.preview(ON, dict(fm.form_from_cfg(ON)), info).split('\n')
        without = fm.preview(ON, dict(fm.form_from_cfg(ON), machine=False), info).split('\n')
        self.assertTrue(any(x.startswith('PoPT: v=1') for x in with_line))
        self.assertFalse(any(x.startswith('PoPT: v=1') for x in without))
        self.assertEqual(without[:2], with_line[:2])                 # sep and human stay

    def test_labels_in_eleven_languages(self):
        for key in NEW:
            texts = [get_strTab(f'bbs_lbl_footer_{key}', lang) for lang in range(11)]
            self.assertTrue(all(t and not t.startswith('bbs_lbl') for t in texts), (key, texts))
            self.assertEqual(len(set(texts)), 11, (key, texts))


class TestDialogSwitches(_r65.TestDialog):
    # only the tests below; the parent's run in test_bbs_settings_footer_r65
    for _n in [n for n in dir(_r65.TestDialog) if n.startswith('test_')]:
        locals()[_n] = None
    del _n

    def checks(self, grp):
        from tkinter import ttk
        return {str(c.cget('variable')): c for c in grp.winfo_children() if isinstance(c, ttk.Checkbutton)}

    def test_three_checkbuttons_with_texts(self):
        grp = self.dialog().group
        checks = self.checks(grp)
        for key in NEW:
            var = str(grp._sw[key])
            self.assertIn(var, checks)
            self.assertEqual(str(checks[var].cget('text')), get_strTab(f'bbs_lbl_footer_{key}', 0))
            self.assertEqual(grp._sw[key].get(), ON[key])

    def test_ok_saves_the_switches(self):
        dlg = self.dialog()
        grp = dlg.group
        grp._sw['machine'].set(False)
        grp._sw['bl'].set(True)
        grp._sw['auto'].set(False)
        self.assertNotIn('PoPT: v=1', grp._preview.cget('text'))      # machine off: the preview follows
        dlg.ok()
        self.spin()
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, machine=False, bl=True, auto=False))
        self.assertEqual(len(self.asked_set()), 1)

    def test_cancel_writes_nothing(self):
        dlg = self.dialog()
        dlg.group._sw['auto'].set(False)
        dlg.cancel()
        self.spin()
        self.assertEqual(self.asked_set(), [])
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), ON)

    def test_keyboard_reaches_and_toggles_each_switch(self):
        dlg = self.dialog()
        grp = dlg.group
        checks = self.checks(grp)
        for key in NEW:
            box = checks[str(grp._sw[key])]
            self.assertNotIn(str(box.cget('takefocus')), ('0', ''), key)     # in the Tab order (ttk default)
            self.assertTrue(box.instate(['!disabled']), key)
            self.assertTrue(box.bind_class('TCheckbutton', '<KeyPress-space>'))  # space presses (ttk class)
            before = grp._sw[key].get()
            box.invoke()                                    # what space does
            self.spin()
            self.assertEqual(grp._sw[key].get(), not before, key)

    def test_preview_still_parses(self):
        grp = self.dialog().group
        grp._sw['machine'].set(False)
        text = grp.preview_text()
        self.assertEqual(text.split('\n')[0], mf.SEP)



if __name__ == '__main__':
    unittest.main()
