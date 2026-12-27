import cli  # noqa: F401  (import order: avoids circular imports)
"""R74 H1 (GUI audit R72, GUI-2-246): tooltips for the frame "Remote GPIO" (Settings > GPIO) and the window
Net > Remote GPIO - before none, among others for "On at most (s)", "Pulse at most (ms)", the MQTT fields, the name
(8 bytes), the sensor pin and "release anyway". The real page and window of tests/test_gui_gpio_remote_frame_r72 and
tests/test_gui_remote_gpio_r72; the texts in 11 languages. Calls MD<n>xxx."""
import unittest

from cfg.string_tab_remote_gpio_tips import STR_TABLE_REMOTE_GPIO_TIPS as TIPS
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from tests.test_gui_gpio_remote_frame_r72 import _FacadePage
from tests.test_gui_remote_gpio_r72 import WindowTest

FRAME = ('enable', 'remote_read', 'remote_set', 'remote_name', 'remote_max_s', 'remote_pulse_ms', 'mqtt_read',
         'mqtt_switch', 'mqtt_max_s', 'mqtt_name', 'sensor', 'sens_read', 'sens_pin', 'confirm')
WINDOW = ('peer', 'own', 'port', 'path', 'open', 'new_peer', 'refresh', 'auto', 'discard', 'pulse', 'on_for')



class TestFrameTips(_FacadePage):
    def test_every_field_has_its_tip(self):
        page, frame = self.page()
        self.assertEqual(sorted(frame._tips), sorted(FRAME))
        widgets = dict(frame._checks, **frame._entries, enable=frame._enable_chk, sensor=frame._sens_box,
                       sens_read=frame._sens_chk, sens_pin=frame._sens_pin, confirm=frame._confirm_btn)
        for key in FRAME:
            with self.subTest(key=key):
                tip = frame._tips[key]
                self.assertIsInstance(tip, Tooltip)
                self.assertIs(tip._widget, widgets[key])
                self.assertTrue(tip._text.strip())
                self.assertIn(tip._text, [get_strTab(k, page._lang) for k in TIPS])
        for key, text in (('remote_name', 'rg_t_name'), ('remote_pulse_ms', 'rg_t_max_pulse'),
                          ('sens_pin', 'rg_t_sens_pin'), ('confirm', 'rg_t_confirm')):
            self.assertEqual(frame._tips[key]._text, get_strTab(text, page._lang))
        self.assertIn('8', frame._tips['remote_name']._text)
        self.assertIn('1-Wire', frame._tips['sens_pin']._text)

    def test_remote_gui_frame_has_them_too(self):
        _page, frame = self.page(remote=True)
        self.assertEqual(sorted(frame._tips), sorted(FRAME))


class TestWindowTips(WindowTest):
    def test_head_and_buttons_have_their_tip(self):
        win = self.win
        self.assertEqual(sorted(win._tips), sorted(WINDOW))
        widgets = {'peer': win._peer_box, 'own': win._own_box, 'port': win._port_box, 'path': win._path_ent,
                   'open': win._open_btn, 'new_peer': win._new_btn, 'refresh': win._refresh_btn,
                   'auto': win._auto_box, 'discard': win._discard_btn, 'pulse': win._d_btns['pulse'],
                   'on_for': win._d_btns['on_for']}
        for key in WINDOW:
            with self.subTest(key=key):
                self.assertIs(win._tips[key]._widget, widgets[key])
                self.assertEqual(win._tips[key]._text, get_strTab('rg_tw_' + key, self.lang))
        self.assertIn('höchstens 2', win._tips['path']._text)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_each_its_own(self):
        self.assertEqual(len(TIPS), len(FRAME) + len(WINDOW))
        for key, texts in TIPS.items():
            with self.subTest(key=key):
                self.assertEqual(len(texts), 11)
                self.assertTrue(all(t.strip() and t == t.strip() for t in texts))
                self.assertGreaterEqual(len(set(texts)), 10)            # a language may share a word (MQTT)
                self.assertEqual(get_strTab(key, 1), texts[1])

    def test_numbers_alike_in_every_language(self):
        import re
        for key, texts in TIPS.items():
            with self.subTest(key=key):
                self.assertEqual({tuple(re.findall(r'\d+', t)) for t in texts}.__len__(), 1, texts)


if __name__ == '__main__':
    unittest.main()
