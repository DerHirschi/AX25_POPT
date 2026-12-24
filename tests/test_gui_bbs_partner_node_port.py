"""R50 (KOORDINATION>GUI-157, part 2): BBS settings, tab Partner - the switch fwd_node_port (DEV-BBS 44aeac223,
default off): 'C <partner> <port>' instead of 'C <partner>' when the own node makes the connect. Usable only with
fwd_via_node. Also: the script step wait greys with noConnect like the script button. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from tkinter import ttk

from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import partner_model as pm
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3


class TestModel(unittest.TestCase):
    def test_only_over_the_own_node(self):
        self.assertFalse(pm.field_states(dict(port_id='0'))['fwd_node_port'])
        self.assertTrue(pm.field_states(dict(port_id='0', fwd_via_node=True))['fwd_node_port'])

    def test_script_wait_greys_with_no_connect(self):
        self.assertTrue(pm.field_states(dict(port_id='0'))['t_o_script'])
        self.assertFalse(pm.field_states(dict(port_id='0', noConnect=True))['t_o_script'])

    def test_texts_in_every_language(self):
        for key in ('bbs_fwd_node_port', 'bbs_tip_fwd_node_port'):
            for lang in range(11):
                self.assertNotEqual(get_strTab(key, lang), key, (key, lang))


class TestSwitch(_bs3._Base):
    def _tab(self, **partner):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(partner)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=_bs3.FakePopt())
        self.addCleanup(tab.destroy_win)
        return tab

    def test_greyed_until_via_node(self):
        tab = self._tab(fwd_via_node=False)
        box = tab._widgets['fwd_node_port']
        self.assertTrue(box.instate(['disabled']))
        tab._vars['fwd_via_node'].set(True)
        tab._update_states()
        self.assertFalse(box.instate(['disabled']))

    def test_saved_on(self):
        tab = self._tab(fwd_via_node=True)
        tab._vars['fwd_node_port'].set(True)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tab.save_config()
        self.assertEqual(tab.errors, [])
        self.assertIs(self.cfg['fwd_bbs_cfg']['MD2BBS']['fwd_node_port'], True)

    def test_old_partner_stays_without_the_key(self):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].pop('fwd_node_port', None)
        tab = self._tab(fwd_via_node=True)
        self.assertFalse(tab._vars['fwd_node_port'].get())
        tab._vars['via_calls'].set('MD5DIG')            # some other change
        tab.save_config()
        # since CONFIG-70 (R50) the factory partner carries fwd_node_port=False: an old partner without the key
        # either stays without it or gets the factory value - never the port to the node switched on
        self.assertIs(self.cfg['fwd_bbs_cfg']['MD2BBS'].get('fwd_node_port', False), False)

    def test_script_wait_greyed_with_no_connect(self):
        tab = self._tab(noConnect=True)
        self.assertTrue(tab._widgets['t_o_script'].instate(['disabled']))


for _name in [n for n in dir(_bs3._Base) if n.startswith('test')]:
    setattr(TestSwitch, _name, None)

if __name__ == '__main__':
    unittest.main()
