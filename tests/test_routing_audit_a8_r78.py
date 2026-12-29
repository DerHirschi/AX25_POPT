"""R78 gap audit A8 (DEV-Koordination LUECKEN_AUDIT_R78.md): routing.stability numbers and routing.check.links were
set in the config file only.
* stability numbers: fields on the page 'route audit' of the routing configuration, an admin (spec
  ROUTING_STABILITAET.md 9.4; R80: remote too, operator / viewer read), saved with the routing config; a bad value
  blocks saving;
* check.links: CLI ROUTING CHECK LINKS ALL | + <call> ... | - <call> ... (sysop), shown in ROUTING CHECK."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from cli.cli_commands.cli_cmd_routing import CliCmdRouting
from core.routing import param_doc
from core.routing.admin import RoutingAdmin
from core.routing.cli_view import show_check
from core.routing.config import STABILITY_LIMITS, getNew_check_cfg
from gui.routing import stab_model as sm
from tests.display_ok import display_ok


class StabModel(unittest.TestCase):

    def test_all_number_keys(self):
        self.assertEqual(set(sm.VALUES), set(STABILITY_LIMITS))

    def test_value_texts_from_stored_and_frozen(self):
        from types import MappingProxyType
        cfg = {'stability': MappingProxyType({'mode': 'active', 'jump_factor': 12, 'hyst_pct': 999})}
        texts = sm.value_texts(cfg)
        self.assertEqual(texts['jump_factor'], '12')
        self.assertEqual(texts['hyst_pct'], str(STABILITY_LIMITS['hyst_pct'][0]))     # out of range: default
        self.assertEqual(sm.value_texts({})['new_dest_max'], str(STABILITY_LIMITS['new_dest_max'][0]))

    def test_collect_values_no_clamping(self):
        values = {key: str(default) for key, (default, _lo, _hi) in STABILITY_LIMITS.items()}
        values.update(jump_factor=' 20 ', hyst_pct='101', demote_hits='x', release_quiet='')
        good, bad = sm.collect_values(values)
        self.assertEqual(good['jump_factor'], 20)
        self.assertEqual(sorted(bad), ['demote_hits', 'hyst_pct', 'release_quiet'])
        self.assertNotIn('hyst_pct', good)

    def test_labels_and_help_path_in_every_language(self):
        for key in sm.VALUES:
            doc_key = sm.doc_key(key)
            self.assertEqual(param_doc.DOC[doc_key].gui[1], 'Configuration › Route audit')
            for lang in range(11):
                self.assertTrue(param_doc.title(doc_key, lang), (key, lang))
        self.assertEqual(param_doc.title('no.such.key'), '')


class CheckLinks(unittest.TestCase):

    def admin(self, links):
        admin = RoutingAdmin.__new__(RoutingAdmin)
        self.store = dict(getNew_check_cfg(), links=list(links))
        admin._change_check = lambda fnc: fnc(self.store)
        return admin

    def test_add_and_remove_in_one_write(self):
        admin = self.admin(['MD1AAA'])
        self.assertEqual(admin.check_links(['md2bbb', 'MD1AAA'], add=True), ['MD1AAA', 'MD2BBB'])
        self.assertEqual(admin.check_links(['MD1AAA', 'MD9ZZZ'], add=False), ['MD2BBB'])
        self.assertEqual(self.store['links'], ['MD2BBB'])

    def test_cli_syntax(self):
        engine = MagicMock()
        for words in ([], ['+'], ['ADD', 'MD1AAA'], ['+', '-'], ['ALL', 'MD1AAA']):
            with self.subTest(words=words):
                self.assertFalse(CliCmdRouting._check_links(engine, words))
        engine.admin.check_links.assert_not_called()
        engine.admin.check_set.assert_not_called()
        self.assertTrue(CliCmdRouting._check_links(engine, ['ALL']))
        engine.admin.check_set.assert_called_once_with(links=[])
        self.assertTrue(CliCmdRouting._check_links(engine, ['-', 'MD1AAA', 'MD2BBB']))
        engine.admin.check_links.assert_called_once_with(['MD1AAA', 'MD2BBB'], add=False)

    def test_cli_needs_sysop(self):
        cli = CliCmdRouting.__new__(CliCmdRouting)
        cli._is_sysop = lambda: False
        engine = MagicMock()
        with patch('cli.cli_commands.cli_cmd_routing.read_lock'):
            cli._check(engine, 'CHECK', ['LINKS', '+', 'MD1AAA'])
        engine.admin.check_links.assert_not_called()

    def test_shown_in_routing_check(self):
        snap = dict(cfg=dict(getNew_check_cfg()), sent=dict(auto=0, manual=0))
        self.assertIn('Links:       all', show_check(snap))
        snap['cfg']['links'] = ['MD1AAA', 'MD2BBB']
        self.assertIn('Links:       MD1AAA MD2BBB', show_check(snap))
        self.assertEqual(param_doc.DOC['check.links'].cli, 'ROUTING CHECK LINKS')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class StabFields(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def config(self, client):
        from gui.routing import tab_config
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        nb.pack(fill=tk.BOTH, expand=True)
        window = MagicMock()
        window.link_addresses = lambda: {}
        window.port_choices.return_value = {1: ('P1', 'KISS')}
        with patch.object(tab_config, 'ui_client_of', lambda _win: client):
            tab = tab_config.ConfigTab(nb, window)
        nb.add(tab, text='tab')
        top.update_idletasks()
        return tab

    def test_read_only_keeps_the_stored_values(self):
        # 9.4 (R80): an admin sets them from the net too; read only is operator / viewer
        tab = self.config(NS(origin='net', role='operator'))
        self.assertEqual(set(tab._stab_values), set(STABILITY_LIMITS))
        stored = dict(tab._cfg.get('stability') or {})
        tab._stab_values['jump_factor'].set('50')
        tab._stab_values['hyst_pct'].set('bad')
        self.assertEqual(tab._collect_stab_values(), ({}, []))
        self.assertEqual(dict(tab._collect().get('stability') or {}), stored)

    def test_local_admin_writes_numbers_and_a_bad_value_blocks(self):
        tab = self.config(NS(origin='local', role='admin'))
        self.assertEqual(tab._stab_values['jump_factor'].get(), str(STABILITY_LIMITS['jump_factor'][0]))
        tab._stab_values['jump_factor'].set('50')
        self.assertEqual(tab._collect()['stability']['jump_factor'], 50)
        tab._stab_values['hyst_pct'].set('101')
        self.assertEqual(tab._collect_stab_values()[1], ['hyst_pct'])
        tab._run_check()
        self.assertIn('disabled', tab._save_btn.state())


if __name__ == '__main__':
    unittest.main()
