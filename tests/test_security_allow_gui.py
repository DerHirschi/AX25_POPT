"""
R39: allow list per port in the security window (tab Calls, sub tab 'Allow list per port',
gui/security/tab_allow.py). Needs a display (xvfb-run).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from unittest.mock import patch

from gui.security import model
from tests import test_security_gui as base

PORTS = [(1, 'Funk 2m', 'KISSSER'), (2, 'AXIP', 'AXIP'), (3, 'Telnet', 'TELNET')]


class TestAllowPage(base.TestWindow):
    def setUp(self):
        typ = patch('core.security.port_allow.port_type', return_value='KISSTCP')   # configured radio ports
        typ.start()
        self.addCleanup(typ.stop)
        ports = patch('core.security.security_ui_window._ports', return_value=PORTS)  # R63: the core's ports
        ports.start()
        self.addCleanup(ports.stop)
        super().setUp()

    def _page(self):
        self.win.show('calls', section='allow')
        tab = self.win.tabs['calls']
        page = tab.allow
        self.assertTrue(self.wait(lambda: page._tree.tree.exists('2')))
        self.assertEqual(tab._sub.select(), str(page))
        return page

    def _select(self, page, port_id):
        page._tree.tree.selection_set(str(port_id))
        self.root.update()

    def test_ports_listed_and_settings_saved(self):
        page = self._page()
        self.assertEqual(sorted(page._tree.tree.get_children('')), ['1', '2', '3'])
        self.assertIn(model.tr('sec_allow_state_off'), page._tree.tree.item('2', 'values')[3])
        self._select(page, 2)
        page._on.set(True)
        page._action.set('ignore')
        page._stations.set('md5box-8')
        page._save()
        self.assertTrue(self.wait(lambda: self.eng.cfg['port_allow'].get('2', {}).get('on')))
        ent = self.eng.cfg['port_allow']['2']
        self.assertEqual((ent['action'], ent['stations']), ('ignore', ['MD5BOX-8']))
        self.assertTrue(self.wait(lambda: model.tr('sec_allow_state_on') in page._tree.tree.item('2', 'values')[3]))
        # R63: the stored values come back over the facade (async): the form shows them a moment later
        self.assertTrue(self.wait(lambda: page._note.cget('text') == model.tr('sec_allow_empty_warn')))

    def test_not_active_never_open(self):
        """ R63: without a running security system the core gives no state - the page says 'not readable',
            never 'open' """
        page = self._page()
        self.eng._cfg['enabled'] = False
        unknown = model.tr('sec_allow_state_unknown')
        self.assertTrue(self.wait(lambda: unknown in page._tree.tree.item('2', 'values')[3]))
        self.assertNotIn(model.tr('sec_allow_state_off'), page._tree.tree.item('2', 'values')[3])

    def test_entries_add_remove(self):
        page = self._page()
        self._select(page, 1)
        page._new.set('*')
        page._add()
        self.assertTrue(self.win._status_var.get().startswith(model.tr('sec_allow_err').split('{')[0]))
        self.assertNotIn('1', self.eng.cfg['port_allow'])         # a lone '*' never reaches the engine
        page._new.set('md7*')
        page._add()
        self.assertTrue(self.wait(lambda: list(page._list.get(0, 'end')) == ['MD7*']))
        page._list.selection_set(0)
        page._remove()
        self.assertTrue(self.wait(lambda: list(page._list.get(0, 'end')) == []))
        self.assertEqual(self.eng.cfg['port_allow']['1']['calls'], [])

    def test_telnet_not_offered(self):
        page = self._page()
        self._select(page, 3)
        self.assertEqual(str(page._on_btn.cget('state')), 'disabled')
        self.assertEqual(page._note.cget('text'), model.tr('sec_allow_telnet'))

    def test_calls_tab_does_not_scroll(self):
        try:
            from gui.gui_classes import guiCL_fit as fit
        except ImportError:
            self.skipTest('guiCL_fit not in this base yet (feature/gui)')
        page = self._page()
        tab = self.win.tabs['calls']
        top = self.win._window
        for size in ('1280x720', '1536x810'):
            top.geometry(size)
            top.update()
            for key in ('block', 'allow'):
                tab._sub.select(tab._pages[key])
                top.update()
                self.assertEqual(fit.overflow(top), [], (size, key))
        self.assertTrue(page.winfo_exists())


    def test_lage_fact_opens_allow_page(self):
        self.sec.admin.port_allow_set(2, who='test', on=True)
        self.win.show('overview')
        tab = self.win.tabs['overview']
        self.assertTrue(self.wait(lambda: tab._facts[6][1].cget('text') == '1 / 0'))
        tab._open_fact('allow')
        self.root.update()
        calls = self.win.tabs['calls']
        self.assertEqual(calls._sub.select(), str(calls.allow))


class TestAllowFactModel(unittest.TestCase):
    def test_fact_values(self):
        facts = dict(model.overview_facts({'status': {'allow_ports': 2, 'allow_refused': 7}}))
        self.assertEqual(facts[model.tr('sec_fact_allow')], '2 / 7')
        facts = dict(model.overview_facts({'status': {'allow_ports': None, 'allow_refused': None}}))
        self.assertEqual(facts[model.tr('sec_fact_allow')], '?')         # unreadable is never 0 (B-0318)
        facts = dict(model.overview_facts({'status': {}}))
        self.assertEqual(facts[model.tr('sec_fact_allow')], '0 / 0')

    def test_texts_in_every_language(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY
        keys = [k for k in STR_TABLE_SECURITY if k.startswith('sec_allow') or k.startswith('sec_calls_sub')]
        keys.append('sec_fact_allow')
        self.assertGreater(len(keys), 25)
        for key in keys:
            texts = STR_TABLE_SECURITY[key]
            self.assertEqual(len(texts), 11, key)
            if key != 'sec_allow_reject_short':                       # 'DM' everywhere
                self.assertTrue(any(t != texts[1] for t in texts[2:]), key)     # translated, not English

# the window tests of the base class run in test_security_gui
for _name in [n for n in dir(base.TestWindow) if n.startswith('test_')]:
    setattr(TestAllowPage, _name, None)

if __name__ == '__main__':
    unittest.main()
