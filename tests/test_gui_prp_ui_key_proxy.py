"""
R61: the settings section "PRP over UI" reads and writes the pair keys through the facade (gui/prp/ui_key_proxy.py
-> prp.ui_keys / prp.ui_key_set / prp.ui_key_remove), not through the key store of the core. core_link is
replaced here by a stand-in that answers like the core (done later, in the Tk thread).
"""
import tkinter as tk
import unittest
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.prp import ui_key_proxy as Px
from gui.settings.prp_ui_section import PRPUISection
from prp.prp_ui.ui_const import format_key

KEY = bytes(range(0xC0, 0xD0))


class FakeLink:
    """ core_link stand-in: query answers at once, call_result keeps done until answer() """
    NO_CORE = 'no connection to the core'

    def __init__(self):
        self.pairs = [['MD1ABC', 'MD2XYZ']]
        self.usable = True
        self.sent = []
        self.waiting = []
        self.queries = 0
        self.refuse = ''
        self.fresh_names = []

    def fresh(self, win, name, **match):
        """ R72 review: the kept prp.ui_keys (core_link.KEPT) forgotten once a change answered """
        self.fresh_names.append(name)
        return 1

    def query(self, win, name, **args):
        assert name == 'prp.ui_keys' and not args
        self.queries += 1
        return {'usable': self.usable, 'pairs': [list(p) for p in self.pairs], 'more': False}

    def call_result(self, win, name, done, **args):
        if self.refuse:
            return 0, self.refuse
        self.sent.append((name, dict(args)))
        self.waiting.append(done)
        return len(self.sent), ''

    def answer(self, ok=True, error='', result=None):
        self.waiting.pop(0)(ok, error, result)


class TestKeyProxy(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.link = FakeLink()
        p = mock.patch.object(Px, 'core_link', self.link)
        p.start()
        self.addCleanup(p.stop)
        self.sec = PRPUISection(self.root, lambda k: STR_TABLE[k][0], own_calls=['MD1ABC'],
                                store=Px.UiKeyProxy(self.root))

    def _rows(self):
        return [tuple(self.sec.tree.item(i, 'values')) for i in self.sec.tree.get_children()]

    def test_list_from_the_facade(self):
        self.assertEqual(self._rows(), [('MD1ABC', 'MD2XYZ')])
        self.assertEqual(self.link.queries, 1)          # pairs and usable from one answer

    def test_unreadable(self):
        self.link.usable = False
        self.sec.refresh()
        self.assertEqual(str(self.sec.msg.cget('foreground')), '#b00020')
        self.assertIn('prp_ui_keys.json', self.sec.msg.cget('text'))

    def test_no_core(self):
        with mock.patch.object(self.link, 'query', lambda *a, **k: None):
            self.sec.refresh()
        self.assertEqual(self._rows(), [])
        self.assertEqual(str(self.sec.msg.cget('foreground')), '#b00020')

    def test_save_sends_the_key_text_and_waits(self):
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('MD3QQQ')
        self.sec.key_var.set(format_key(KEY))
        self.assertTrue(self.sec.save_key())
        self.assertEqual(self.link.sent, [('prp.ui_key_set', {'own': 'MD1ABC', 'peer': 'MD3QQQ',
                                                                'secret': format_key(KEY)})])
        self.assertEqual(self.sec.key_var.get(), '')      # KANN 2: cleared when it is sent, before the answer
        self.link.pairs.append(['MD1ABC', 'MD3QQQ'])
        self.assertEqual(self.link.fresh_names, [])
        self.link.answer(True, '', {'own': 'MD1ABC', 'peer': 'MD3QQQ'})
        self.assertEqual(self.link.fresh_names, ['prp.ui_keys'])     # the kept pairs read anew
        self.assertEqual(self.sec.key_var.get(), '')
        self.assertIn('MD1ABC - MD3QQQ', self.sec.msg.cget('text'))
        self.assertIn(('MD1ABC', 'MD3QQQ'), self._rows())

    def test_save_refused_by_the_core(self):
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('MD3QQQ')
        self.sec.key_var.set(format_key(KEY))
        self.sec.save_key()
        self.link.answer(False, 'prp.ui_key_set: key file not readable')
        self.assertIn('prp_ui_keys.json', self.sec.msg.cget('text'))
        self.assertEqual(self.sec.key_var.get(), '')      # KANN 2: cleared, though nothing was stored

    def test_not_sent(self):
        self.link.refuse = 'no connection to the core'
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('MD3QQQ')
        self.sec.key_var.set(format_key(KEY))
        self.sec.save_key()
        self.assertEqual(str(self.sec.msg.cget('foreground')), '#b00020')
        self.assertIn('no connection', self.sec.msg.cget('text'))
        self.assertEqual(self.sec.key_var.get(), '')      # KANN 2: cleared, though not sent

    def test_bad_key_not_sent(self):
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('MD3QQQ')
        self.sec.key_var.set('12')
        self.assertFalse(self.sec.save_key())
        self.assertEqual(self.link.sent, [])
        self.assertEqual(self.sec.key_var.get(), '12')    # did not parse: went nowhere, stays to correct

    def test_remove(self):
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('MD2XYZ')
        self.assertTrue(self.sec.remove_key())
        self.assertEqual(self.link.sent, [('prp.ui_key_remove', {'own': 'MD1ABC', 'peer': 'MD2XYZ'})])
        self.link.pairs.clear()
        self.link.answer(True, '', {'removed': True, 'reason': ''})
        self.assertEqual(self._rows(), [])
        self.assertIn('MD1ABC - MD2XYZ', self.sec.msg.cget('text'))


class TestPageUsesTheProxy(unittest.TestCase):
    def test_prp_page_gives_the_section_the_proxy(self):
        from gui.settings import guiPRPSettings
        seen = {}

        def section(parent, get, own_calls=(), store=None):
            seen['store'] = store
            return PRPUISection(parent, get, own_calls, store=store)
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with mock.patch.object(guiPRPSettings, 'PRPUISection', section), \
                mock.patch.object(Px, 'core_link', FakeLink()):
            guiPRPSettings.PRPSettings(root)
        self.assertIsInstance(seen['store'], Px.UiKeyProxy)


if __name__ == '__main__':
    unittest.main()
