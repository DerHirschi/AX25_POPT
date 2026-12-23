"""Bug hunt R48 (Testwache, a7bf76955), finding H48-GUI-1 only (DEV-GUI; H48-GUI-2/3 are DEV-BBS's and stay in
the Testwache report): BBS settings, tab Partner - greyed fields that keep stale values.
Echtdaten scenario: node and box in one PoPT on an AXIP port; an old partner entry still has Via = own node call
and AXIP 127.0.0.1:<own AXIP port>. The help (fwdnode) says: 'Haken setzen, Via und AXIP-Adresse leeren' (case 4)
and 'Port: der Funkport. AXIP-Adresse: keine' (case 3).
H48-GUI-1: fwd_via_node / a non-AXIP port grey Via and the AXIP address while they still hold the stale values:
           the warning stays, 'repair' is hidden, the values are saved, a wrong Via blocks saving.
Calls MD<n>xxx, addresses 192.0.2.x / loopback only. The GUI part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from tkinter import ttk

import test_bbs_settings_bs3 as _bs3


class _Tab(_bs3._Base):
    def _tab(self, **partner):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(partner)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=_bs3.FakePopt(), axip_lookup={})
        self.addCleanup(tab.destroy_win)
        self.assertEqual(tab._call, 'MD2BBS')
        return tab


class TestH48Gui1StaleGreyed(_Tab):
    def test_via_node_first_then_clear(self):
        """ help case 4 in its order: switch on, then empty Via and the AXIP address """
        tab = self._tab(port_id=3, via_calls=['MD3STA'], axip_add=('127.0.0.1', 10093))
        self.assertEqual(set(tab._field_warn), {'via_calls', 'axip_host'})
        tab._vars['fwd_via_node'].set(True)
        tab._update_states()
        self.assertEqual(set(tab._field_warn), {'via_calls', 'axip_host'}, 'the warnings stay')
        # the sysop must be able to remove what the warning names
        self.assertFalse(tab._widgets['via_calls'].instate(['disabled']), 'stale own Via greyed, repair hidden')
        self.assertFalse(tab._widgets['axip_host'].instate(['disabled']), 'stale 127.0.0.1 greyed')
        tab._vars['via_calls'].set('')
        tab._vars['axip_host'].set('')
        tab._vars['axip_port'].set('')
        tab._update_states()
        self.assertEqual(tab._field_warn, {})
        self.assertTrue(tab._widgets['via_calls'].instate(['disabled']), 'empty: greyed again (BBS-74c)')
        self.assertTrue(tab.save_config())
        self.assertEqual(tab.errors, [])
        entry = self.cfg['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual((entry['via_calls'], tuple(entry['axip_add']), entry['fwd_via_node']), ([], ('', 0), True))

    def test_radio_port_first_then_clear(self):
        """ help case 3 in its order: the radio port, then no AXIP address """
        tab = self._tab(port_id=3, axip_add=('127.0.0.1', 10093))
        self.assertIn('axip_host', tab._field_warn)
        radio = [t for t, pid in tab._port_choice.items() if pid == '0'][0]
        tab._vars['port_id'].set(radio)
        tab._port_changed()
        self.assertIn('axip_host', tab._field_warn, 'the warning stays')
        self.assertFalse(tab._widgets['axip_host'].instate(['disabled']), 'stale 127.0.0.1 greyed on the radio port')
        tab._vars['axip_host'].set('')
        tab._vars['axip_port'].set('')
        tab._update_states()
        self.assertEqual(tab._field_warn, {})
        self.assertTrue(tab.save_config())
        self.assertEqual(tuple(self.cfg['fwd_bbs_cfg']['MD2BBS']['axip_add']), ('', 0))

    def test_via_node_wrong_via_blocks_save(self):
        """ a wrong Via under fwd_via_node: saving is refused and the field to correct it is greyed """
        tab = self._tab(port_id=3, axip_add=('192.0.2.10', 10093))
        tab._vars['via_calls'].set('MD5DIG-99')
        tab._vars['fwd_via_node'].set(True)
        tab._update_states()
        ok = tab.save_config()
        blocked = not ok and bool(tab.errors)
        self.assertFalse(blocked and tab._widgets['via_calls'].instate(['disabled']),
                         f'save refused ({tab.errors}) and Via greyed')


for _name in [n for n in dir(_bs3._Base) if n.startswith('test')]:
    setattr(TestH48Gui1StaleGreyed, _name, None)

if __name__ == '__main__':
    unittest.main()
