"""C9 (KOORDINATION>BBS-247): the per state timeout fields in the partner tab (group Times), one row (BBS-251), saved through
partner_model. Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from test_bbs_settings_bs3 import _Base


class TestStateFields(_Base):

    def test_four_fields_in_one_box_one_row(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertEqual(len({self.tab._widgets[f].master for f in pm.STATE_FIELDS}), 1)
        cells = [(int(self.tab._widgets[f].grid_info()['row']), int(self.tab._widgets[f].grid_info()['column']))
                 for f in pm.STATE_FIELDS]
        self.assertEqual(cells, [(0, 1), (0, 3), (0, 5), (0, 7)])

    def test_sf_password_hint_in_the_tooltip(self):
        """ BBS-251 full fit: the hint left the login group for the tooltip of the choice (as the mode hint, R48) """
        login = self.tab._widgets['sf_pw_type'].master
        hint = self.tab._get('bbs_fwd_sf_pw_hint')
        self.assertFalse([w for w in login.winfo_children() if str(w.cget('text') if 'text' in w.keys() else '')
                          == hint])
        combo = self.tab._widgets['sf_pw_type']
        texts = [str(getattr(tip, 'text', '')) for tip, _b in self.tab._tips if tip is not None and tip._widget is combo]
        self.assertTrue(any(hint in t for t in texts), texts)

    def test_set_and_save(self):
        self.tab._vars['t_o_state.login'].set('3')
        self.tab._vars['t_o_state.rx'].set('90')
        self.tab._tree.selection_set('MD4BBS')
        self.tab.update()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['t_o_state'], {'login': 3, 'rx': 90})
        self.tab._tree.selection_set('MD2BBS')
        self.tab.update()
        self.assertEqual(self.tab._vars['t_o_state.rx'].get(), '90')
        self.assertEqual(self.tab._vars['t_o_state.wait'].get(), '')

    def test_wrong_value_keeps_the_partner(self):
        self.tab._vars['t_o_state.tx'].set('abc')
        self.tab._tree.selection_set('MD4BBS')
        self.tab.update()
        self.assertEqual(self.tab._call, 'MD2BBS')
        self.assertIn('abc', self.tab._err_label.cget('text'))


if __name__ == '__main__':
    unittest.main()
