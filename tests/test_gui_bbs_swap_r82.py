"""
PRIO 185 SWAP S3: the dialog 'SWAP rules ...' from the Reject / Hold tab of the BBS settings window. Add / set /
delete / move on a copy of the list; OK writes it into the window's copy (K1: unchanged writes nothing) and the
window saves it over apply_cfg; Cancel writes nothing; an invalid rule is never taken (the note says why); one
dialog at a time; an error of the window save is shown at the Reject / Hold tab. The model (swap_model) is
tested on its own. Calls MD<n>xxx. Needs a display (xvfb).
"""
import cli  # noqa: F401  (import order)
import unittest

from gui.bbs_gui.bbs_settings import swap_model as smod
from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
from test_bbs_settings_bs3 import TestWindow


def form(**kw):
    f = {'msg_typ': '', 'from_call': '', 'to_call': '', 'via': '', 'new_to': '', 'new_via': '', 'transit': True}
    f.update(kw)
    return f


class Model(unittest.TestCase):
    def test_form_rule_round_trip(self):
        rule = smod.rule_of(form(msg_typ='p', to_call=' md5xyz ', new_to='md6aaa', transit=False))
        self.assertEqual((rule['msg_typ'], rule['to_call'], rule['new_to'], rule['transit']),
                         ('P', 'MD5XYZ', 'MD6AAA', False))
        self.assertEqual(smod.form_of(rule)['to_call'], 'MD5XYZ')
        self.assertEqual(smod.rule_of(form(msg_typ='X', to_call='A', new_to='B'))['msg_typ'], 'X')
        self.assertEqual(smod.check(smod.rule_of(form(msg_typ='X', to_call='A', new_to='B'))), 'bbs_err_swap_typ')

    def test_add_put_delete_move(self):
        r1 = smod.rule_of(form(to_call='MD5XYZ', new_to='MD6AAA'))
        r2 = smod.rule_of(form(via='DL', new_via='DEU'))
        rules, err, index = smod.add([], r1)
        self.assertEqual((err, index), ('', 0))
        rules, err, index = smod.add(rules, r2)
        self.assertEqual((len(rules), index), (2, 1))
        self.assertEqual(smod.add(rules, r1), (rules, '', 0))                 # the same rule twice: once
        self.assertEqual(smod.add(rules, smod.rule_of(form(to_call='*', new_to='A')))[1], 'bbs_err_swap_pattern')
        self.assertEqual(smod.add([r1] * 100, r2)[1], 'bbs_err_swap_many')
        self.assertEqual(smod.put(rules, 5, r1)[1], 'bbs_err_swap_none')
        self.assertEqual(smod.put(rules, None, r1)[1], 'bbs_err_swap_none')
        self.assertEqual(smod.put(rules, 0, r2)[0], [r2, r2])
        moved, to = smod.move(rules, 1, -1)
        self.assertEqual((moved, to), ([r2, r1], 0))
        self.assertEqual(smod.move(rules, 0, -1), (rules, 0))                # at the top: stays
        self.assertEqual(smod.delete(rules, 0), [r2])
        self.assertEqual(smod.delete(rules, 9), rules)
        self.assertEqual(smod.check(smod.rule_of(form(to_call='A' * 41, new_to='B'))), 'bbs_err_swap_long')

    def test_write_only_a_change(self):
        r1 = smod.rule_of(form(to_call='MD5XYZ', new_to='MD6AAA'))
        cfg = {}
        self.assertFalse(smod.write(cfg, []))
        self.assertNotIn('swap_tab', cfg)
        self.assertTrue(smod.write(cfg, [r1]))
        self.assertEqual(cfg['swap_tab'], [r1])
        self.assertFalse(smod.write(cfg, smod.rules_of(cfg)))

    def test_rows(self):
        r1 = smod.rule_of(form(to_call='MD5XYZ', new_to='MD6AAA', transit=False))
        self.assertEqual(smod.row(0, r1, 'P+B', 'yes', 'no'), ('1', 'P+B', '', 'MD5XYZ', '', 'MD6AAA', '', 'no'))
        self.assertEqual(smod.row(1, 'x', 'P+B', 'yes', 'no')[1], '?')

    def test_errors_go_to_the_reject_tab(self):
        self.assertEqual(bss.tab_of('swap_tab.3'), 'reject_settings')
        self.assertEqual(bss.tab_of('swap_tab'), 'reject_settings')
        self.assertTrue(bss.field_label('swap_tab.3', 1).endswith(' 4'))
        line = bss.error_line(('swap_tab.0', 'bbs_err_swap_pattern', ''), 1)
        self.assertIn('* only at the end', line)


class Dialog(TestWindow):
    def dialog(self):
        tab = self.win._tab_list['reject_settings']
        self.win._tabControl.select(tab)
        self.win.update()
        return tab, tab.open_swap()

    def fill(self, dlg, **kw):
        f = form(**kw)
        for key, var in dlg._vars.items():
            var.set(f[key])
        dlg._typ.set(f['msg_typ'] or dlg._tr('bbs_swap_both'))
        dlg._transit.set(f['transit'])

    def test_add_ok_and_the_window_saves_it(self):
        _tab, dlg = self.dialog()
        self.fill(dlg, to_call='md5xyz', new_to='md6aaa')
        self.assertTrue(dlg.add_rule())
        self.assertEqual(len(dlg._tree.get_children()), 1)
        self.assertTrue(dlg.ok())
        self.assertEqual(self.win._pms_cfg['swap_tab'][0]['new_to'], 'MD6AAA')
        self.assertTrue(self.win.has_changes())
        self.win._ok_btn()
        cfg = self.bbs.apply_cfg.call_args[0][0]
        self.assertEqual(cfg['swap_tab'][0]['to_call'], 'MD5XYZ')

    def test_invalid_rule_is_not_taken(self):
        tab, dlg = self.dialog()
        self.fill(dlg, to_call='*', new_to='MD6AAA')
        self.assertFalse(dlg.add_rule())
        self.assertEqual(dlg._tree.get_children(), ())
        self.assertEqual(dlg._note.get(), dlg._tr('bbs_err_swap_pattern'))
        self.fill(dlg, to_call='MD5\rXYZ', new_to='MD6AAA')
        self.assertFalse(dlg.add_rule())
        self.assertIs(tab._swap_win, dlg)

    def test_select_set_move_delete(self):
        _tab, dlg = self.dialog()
        self.fill(dlg, to_call='MD5XYZ', new_to='MD6AAA')
        dlg.add_rule()
        self.fill(dlg, via='DL', new_via='DEU', msg_typ='B')
        dlg.add_rule()
        dlg._tree.selection_set('0')
        dlg._selected()
        self.assertEqual(dlg.form_now()['to_call'], 'MD5XYZ')
        dlg._vars['new_to'].set('MD7BBB')
        self.assertTrue(dlg.set_rule())
        self.assertEqual(dlg._rules[0]['new_to'], 'MD7BBB')
        dlg._tree.selection_set('1')
        dlg.move(-1)
        self.assertEqual(dlg._rules[0]['new_via'], 'DEU')
        self.assertEqual(dlg._tree.selection(), ('0',))
        dlg.del_rule()
        self.assertEqual([r['new_to'] for r in dlg._rules], ['MD7BBB'])

    def test_cancel_and_unchanged_write_nothing(self):
        _tab, dlg = self.dialog()
        self.fill(dlg, to_call='MD5XYZ', new_to='MD6AAA')
        dlg.add_rule()
        dlg.close()
        self.assertEqual(self.win._pms_cfg.get('swap_tab', []), [])
        _tab, dlg = self.dialog()
        self.assertTrue(dlg.ok())                                           # nothing changed: nothing written
        self.assertEqual(self.win._pms_cfg.get('swap_tab', []), [])
        self.assertEqual(self.win._pms_cfg, self.win._pms_cfg0)           # (the old tab counts a visit itself)

    def test_one_at_a_time_and_button(self):
        tab, dlg = self.dialog()
        self.assertIs(tab.open_swap(), dlg)
        dlg.close()
        self.assertIsNot(tab.open_swap(), dlg)
        self.assertEqual(tab._swap_btn.cget('text'), tab._getTabStr('bbs_swap_btn'))


for _name in [n for n in dir(TestWindow) if n.startswith('test') and n not in Dialog.__dict__]:
    setattr(Dialog, _name, None)            # the tests of TestWindow run in their own module
del TestWindow


if __name__ == '__main__':
    unittest.main()
