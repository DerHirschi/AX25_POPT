"""
R83 (KOORDINATION, user decision: paho-mqtt optional, offered by the installer): the core tells the settings page
whether its Python has paho-mqtt (query mqtt.paho, admin, local only - an admin of the remote GUI reaches it), with
the pip command for the core's venv. Without paho (or too old) the page shows a clear red line on top; with paho, or
without an answer, none. Texts in 11 languages; the page still fits (test_gui_mqtt_settings_gaps_r73 shows the
line in every language and theme).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from test_gui_mqtt_settings_r72 import TestPage as _PageBase
from ui_port_area_check import AreaContract
from test_ui_port_s2_facade import fake_core

PIP = "/opt/popt/app/venv/bin/python -m pip install 'paho-mqtt>=2.1,<2.2'"


class TestMqttUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'mqtt_client.mqtt_ui_port'
    AREA = 'mqtt'
    SAMPLE_ARGS = {}

    def make_core(self):
        return fake_core()


class TestQuery(unittest.TestCase):
    def answer(self, state):
        from mqtt_client import mqtt_ui_port as mu
        from core.ui_port import QUERIES
        with mock.patch.object(mu, 'paho_state', return_value=state):
            return QUERIES['mqtt.paho'].fnc(fake_core())

    def test_states_and_pip(self):
        from mqtt_client import mqtt_ui_port as mu
        self.assertEqual(self.answer('ok'), {'paho': 'ok', 'pip': ''})
        for state in ('no_paho', 'paho_old'):
            got = self.answer(state)
            self.assertEqual(got['paho'], state)
            self.assertIn("-m pip install 'paho-mqtt>=2.1,<2.2'", got['pip'])
        self.assertEqual(self.answer('strange')['paho'], 'no_paho')          # unknown: missing (fail closed)
        self.assertEqual(mu.pip_command('/x y/python'), "'/x y/python' -m pip install 'paho-mqtt>=2.1,<2.2'")

    def test_admin_local_only(self):
        from core.ui_port import QUERIES
        q = QUERIES['mqtt.paho']
        self.assertEqual((q.role, q.local_only), ('admin', True))

    def test_pin_as_the_installer(self):
        import os
        from mqtt_client.mqtt_ui_port import PAHO_REQ
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for script in ('install_popt.sh', 'update_popt.sh'):
            with open(os.path.join(here, 'doc', 'Scripts', script), encoding='utf-8') as f:
                self.assertIn(f"PAHO_REQ='{PAHO_REQ}'", f.read(), script)


class TestModel(unittest.TestCase):
    def test_note_and_pip(self):
        from gui.settings import mqtt_model as mm
        self.assertEqual(mm.paho_note(True, {'paho': 'no_paho'}), 'mqtt_s_paho_missing')
        self.assertEqual(mm.paho_note(True, {'paho': 'paho_old'}), 'mqtt_s_paho_old')
        for ok, answer in ((True, {'paho': 'ok'}), (False, {'paho': 'no_paho'}), (True, None), (True, 'no_paho')):
            self.assertEqual(mm.paho_note(ok, answer), '', (ok, answer))
        self.assertEqual(mm.paho_pip({'pip': PIP}), PIP)
        for bad in ({'pip': ''}, {'pip': 'a\nb'}, {'pip': 'x' * 400}, {'pip': 3}, None):
            self.assertEqual(mm.paho_pip(bad), mm.PIP_GENERIC, bad)

    def test_eleven_languages(self):
        for key in ('mqtt_s_paho_missing', 'mqtt_s_paho_old'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            with self.subTest(key=key):
                self.assertNotIn(key, texts)
                self.assertTrue(all(t.count('{}') == 1 and 'paho-mqtt' in t for t in texts))
                self.assertEqual(len(set(texts)), 11)


class TestNote(_PageBase):
    def build_with(self, answer, ok=True, remote=False):
        def query_then(win, name, done, **_args):
            self.asked.append(name)
            done(ok, '' if ok else 'x', answer)
            return -1
        self.asked = []
        with mock.patch('gui.settings.core_link.query_then', query_then):
            return self.build(remote)

    def test_missing_red_with_pip_local_and_remote(self):
        for remote in (False, True):
            with self.subTest(remote=remote):
                tab = self.build_with({'paho': 'no_paho', 'pip': PIP}, remote=remote)
                self.assertEqual(self.asked, ['mqtt.paho'])                 # from the core, also remote
                label = tab._paho_label
                self.assertTrue(label.grid_info())                           # shown (the test root is withdrawn)
                self.assertIn(tab._get('mqtt_s_paho_missing').format(PIP), label.cget('text'))
                from gui.settings.port_settings.common import state_color
                self.assertEqual(str(label.cget('foreground')), state_color(label, 'down'))

    def test_old(self):
        tab = self.build_with({'paho': 'paho_old', 'pip': PIP})
        self.assertIn(tab._get('mqtt_s_paho_old').format(PIP), tab._paho_label.cget('text'))

    def test_counter_ok_or_no_answer_no_line(self):
        for answer, ok in (({'paho': 'ok', 'pip': ''}, True), ({'paho': 'no_paho', 'pip': PIP}, False), (None, True)):
            with self.subTest(answer=answer, ok=ok):
                tab = self.build_with(answer, ok)
                self.assertEqual(tab._paho_label.grid_info(), {})

    def test_closed_page_no_error(self):
        tab = self.build_with({'paho': 'ok'})
        tab.destroy()
        tab._paho_answer(True, '', {'paho': 'no_paho', 'pip': PIP})        # no TclError


if __name__ == '__main__':
    unittest.main()
