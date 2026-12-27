"""
N203 (user): Port settings > Telnet > "Greeting before the login" - the core cuts silently at 2000 characters
(ax25/ax25_ports/telnet/config.normalize_telnet_cfg). A counter "n/2000" under the field, red above; saving a longer
text says it is cut. The counter only counts: the text is never rewritten, the cursor stays (1cd8582aa).
The real port tab as tests/test_telnet_port_settings.TestPortTab builds it.
"""
import cli  # noqa: F401
import unittest
from unittest.mock import patch

from ax25.ax25_ports.telnet.config import normalize_telnet_cfg
from cfg.string_tab_telnet import STR_TABLE_TELNET
from gui.settings.port_settings import model

try:
    from tests import test_telnet_port_settings as base
except ImportError:
    import test_telnet_port_settings as base


class TestLimit(unittest.TestCase):
    def test_the_page_counts_against_the_core_s_limit(self):
        self.assertEqual(len(normalize_telnet_cfg({'banner': 'x' * 2500})['banner']), model.BANNER_MAX)
        self.assertEqual(model.banner_count('x' * 2000), (2000, False))
        self.assertEqual(model.banner_count('x' * 2001), (2001, True))
        self.assertEqual(model.banner_count(None), (0, False))

    def test_texts_in_eleven_languages(self):
        for key, holes in (('tn_banner_count', 2), ('tn_banner_cut', 2)):
            texts = STR_TABLE_TELNET[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.count('{}') == holes for t in texts), key)


class TestBannerCounter(unittest.TestCase):
    setUpClass = classmethod(base.TestPortTab.setUpClass.__func__)
    tearDownClass = classmethod(base.TestPortTab.tearDownClass.__func__)
    setUp = base.TestPortTab.setUp
    tearDown = base.TestPortTab.tearDown

    def telnet(self, banner=''):
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        text = self.tab._banner_text
        if banner:                                  # the tab's form was read at its start: into the field
            text.insert('1.0', banner)
        self.root.update()
        return text

    def count(self) -> str:
        self.root.update()
        return self.tab._banner_count.cget('text')

    def red(self) -> bool:
        return str(self.tab._banner_count.cget('foreground')) not in ('', 'None')

    def test_counter_follows_typing_and_turns_red_above_the_limit(self):
        text = self.telnet()
        get = self.tab._get
        self.assertEqual(self.count(), get('tn_banner_count').format(0, 2000))
        text.insert('1.0', 'x' * 2000)
        self.assertEqual(self.count(), get('tn_banner_count').format(2000, 2000))
        self.assertFalse(self.red())
        text.insert('end', 'y')
        self.assertEqual(self.count(), get('tn_banner_count').format(2001, 2000))
        self.assertTrue(self.red())
        text.delete('end-2c', 'end-1c')
        self.assertEqual(self.count(), get('tn_banner_count').format(2000, 2000))
        self.assertFalse(self.red())

    def test_typing_in_the_middle_keeps_the_cursor_and_the_text(self):
        text = self.telnet('Welcome to MD2ABC\nplease log in')
        text.mark_set('insert', '1.8')
        text.insert('insert', 'X')
        self.count()
        self.assertEqual(text.index('insert'), '1.9')
        self.assertEqual(text.get('1.0', 'end-1c'), 'Welcome Xto MD2ABC\nplease log in')
        self.assertEqual(self.count(), self.tab._get('tn_banner_count').format(32, 2000))

    def test_saving_a_longer_greeting_says_it_is_cut(self):
        from gui.settings.port_settings import tab as tab_mod
        text = self.telnet()
        text.insert('1.0', 'z' * 2050)
        with patch.object(tab_mod.messagebox, 'showwarning') as warn:
            self.tab.set_vars_to_cfg()
        self.assertEqual(warn.call_count, 1)
        self.assertIn('2050', warn.call_args[0][1])
        self.assertIn('2000', warn.call_args[0][1])
        text.delete('1.0', 'end')
        text.insert('1.0', 'short')
        with patch.object(tab_mod.messagebox, 'showwarning') as warn:
            self.tab.set_vars_to_cfg()
        warn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
